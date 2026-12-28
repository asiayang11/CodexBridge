"""Private, process-local Chrome DevTools Protocol transport for a child Electron app."""
import fcntl
import itertools
import json
import os
import queue
import signal
import threading


class Pipe:
    def __init__(self, executable, args, on_event=None):
        self.on_event = on_event or (lambda *a: None)
        self.closed = threading.Event()
        self.pending = {}
        self.ids = itertools.count(1)
        self.lock = threading.Lock()
        # Chromium reads fd 3 and writes fd 4. Allocate non-overlapping dup2 sources.
        child_in, self.writer = os.pipe()
        self.reader, child_out = os.pipe()
        actions = [(os.POSIX_SPAWN_OPEN, i, os.devnull, os.O_RDWR, 0) for i in (0, 1, 2)]
        src = [fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 5) for fd in (child_in, child_out)]
        actions.extend((os.POSIX_SPAWN_DUP2, fd, i) for i, fd in enumerate(src, 3))
        env = {k: v for k, v in os.environ.items() if k not in
               ('ELECTRON_RUN_AS_NODE', 'NODE_OPTIONS', 'CODEX_THREAD_ID', 'CODEX_SHELL')}
        try:
            self.pid = os.posix_spawn(executable, [executable, '--remote-debugging-pipe', *args],
                                      env, file_actions=actions, setpgroup=0)
        except BaseException:
            os.close(self.reader)
            os.close(self.writer)
            raise
        finally:
            for fd in [child_in, child_out, *src]:
                os.close(fd)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        buf = bytearray()
        try:
            while True:
                block = os.read(self.reader, 65536)
                if not block:
                    return
                buf.extend(block)
                while b'\0' in buf:
                    end = buf.index(0)
                    raw = buf[:end]
                    del buf[:end + 1]
                    if not raw:
                        continue
                    msg = json.loads(raw)
                    if 'id' in msg:
                        q = self.pending.get(msg['id'])
                        if q is not None:
                            q.put(msg)
                    elif 'method' in msg:
                        self.on_event(msg.get('sessionId'), msg['method'], msg.get('params', {}))
        except (OSError, ValueError):
            pass
        finally:
            self.closed.set()
            for q in list(self.pending.values()):
                q.put(None)
            os.close(self.reader)
            os.close(self.writer)

    def call(self, method, params=None, session=None, timeout=8):
        idx = next(self.ids)
        msg = dict(id=idx, method=method, params=params or {})
        if session:
            msg["sessionId"] = session
        view = memoryview(json.dumps(msg, ensure_ascii=False).encode() + b'\0')
        q = self.pending[idx] = queue.SimpleQueue()
        try:
            with self.lock:
                if self.closed.is_set():
                    raise ConnectionError('CDP 管道已关闭')
                while view:
                    view = view[os.write(self.writer, view):]
            reply = q.get(timeout=timeout)
            if not reply:
                raise ConnectionError('应用已退出或该版本未启用 CDP 管道')
            if 'error' in reply:
                raise RuntimeError(method + ' · ' + reply['error']['message'])
            return reply['result']
        except queue.Empty:
            raise TimeoutError(method + ' 超时') from None
        finally:
            self.pending.pop(idx, None)
