"""Offline project/list adapter tests with a synthetic stdio service."""
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import project_catalog
import transport


FAKE = r"""
import json,sys
def read():
    return json.loads(input())
def reply(request, **result):
    print(json.dumps(dict(id=request['id'], result=result)), flush=True)

request = read()
assert request['method'] == 'initialize'
assert request['params']['capabilities']['experimentalApi'] is True
reply(request, userAgent='fixture')
assert read() == {'method':'initialized'}
request = read()
assert request['method'] == 'project/list'
assert request['params'] == {'limit':100}
root, mode = sys.argv[1:]
if mode == 'error':
    print(json.dumps(dict(id=request['id'],error=dict(code=-32600, message='secret'))), flush=True)
    sys.exit()
if mode == 'malformed':
    reply(request, data='bad shape')
    sys.exit()
rows = [
    dict(id='b',name='双仓项目', roots=[dict(path=root+'/b/'),dict(path=root+'/b/./'),
                                   dict(path=root+'/a')], metadata={'other':'omit'}),
    dict(id='a',name='', roots=[dict(path='relative'),dict(path=root+'/a')]),
    dict(id='x',roots=[{},None,0,'',dict(path='/'),dict(path='relative')]),
    dict(id=' ', roots=[dict(path=root)]), None, {'roots':[]}, {'id':'no roots'},
]
reply(request, data=rows, nextCursor='page2')
request = read()
assert request['method'] == 'project/list'
assert request['params'] == {'limit':100, 'cursor':'page2'}
reply(request, data=[rows[0], dict(id='c', roots=[dict(path=root+'/c')])],
      nextCursor='page2' if mode == 'cycle' else None)
assert not sys.stdin.read()
"""


class CatalogTests(unittest.TestCase):
    def read(self, root, mode):
        with patch.object(transport, "_COMMAND", (sys.executable, "-c", FAKE, root, mode)):
            return project_catalog.list_projects()

    def test_paging_order_and_filtering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            for name in "abc":
                os.mkdir(os.path.join(root, name))
            self.assertEqual(self.read(root, "normal"), [
                dict(id="b", name="双仓项目", roots=[root + "/b", root + "/a"]),
                dict(id="a", name="a", roots=[root + "/a"]),
                dict(id="c", name="c", roots=[root + "/c"]),
            ])

    def test_bad_response_and_unsupported_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            for mode, expected in [("cycle", "游标"), ("malformed", "项目列表"), ("error", "-32600")]:
                with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, expected) as err:
                    self.read(tmp, mode)
                self.assertNotIn("secret", str(err.exception))
