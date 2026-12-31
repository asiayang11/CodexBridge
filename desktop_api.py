"""Shared entry point for the desktop and workspace CLI."""
from pathlib import Path

import transport
from collaboration.service import Collaboration
from learning.service import Learning
from project_catalog import index_projects
from workspace import require, text_field

SPACE_HOME = Path.home() / "Library/Application Support/CodexBridge"


class Dashboard:
    def __init__(self, base=SPACE_HOME, executor=transport.execute, catalog=lambda: (), converse=None,
                 models=transport.list_models, planner=None, learner=None, skills=None):
        self.base = Path(base)
        self._catalog = catalog
        self._models = models
        self.collaboration = Collaboration(self.base, self.catalog, self.models, executor, converse, planner)
        self.learning = Learning(self.base, self.catalog, learner, skills)

    def catalog(self):
        return index_projects(self._catalog)

    def models(self):
        return self._models()

    def close(self, wait=True):
        self.collaboration.stop_accepting()
        self.learning.close(wait)
        self.collaboration.shutdown(wait)

    def saved_feature(self, sid, fid):
        return self.collaboration.saved_feature(sid, fid)

    def handle(self, request: dict) -> dict:
        require(isinstance(request, dict), "操作请求格式错误")
        req = dict(request)
        op = text_field(req, "op")
        req.pop("op")
        if op == "catalog":
            require(not req, "查询参数错误")
            return dict(catalog=list(self.catalog().values()))
        if op == "models":
            require(not req, "模型列表参数无效")
            return self.models()
        if op.startswith("learning"):
            return self.learning.handle(op, req)
        return self.collaboration.handle(op, req)
