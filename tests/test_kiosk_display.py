import importlib.util
import os
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

MODULE = os.path.join(os.path.dirname(__file__), "..",
                      "modules", "kiosk-display", "map_server.py")


def load_server_module():
    spec = importlib.util.spec_from_file_location("map_server", MODULE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def server(tmp_path):
    mod = load_server_module()
    frame = tmp_path / "big-screen.png"
    html = mod.HTML_TEMPLATE.format(title="Sky Map").encode("utf-8")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0),
                                mod.make_handler(str(frame), html))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield "http://127.0.0.1:%d" % httpd.server_address[1], frame
    httpd.shutdown()


def get(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status, resp.headers.get_content_type(), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get_content_type(), e.read()


def test_viewer_page_is_the_only_document(server):
    base, _frame = server
    status, ctype, body = get(base + "/")
    assert status == 200 and ctype == "text/html"
    assert b"/map.png" in body  # the page shows the frame, nothing else


def test_frame_503_until_first_frame_exists(server):
    base, _frame = server
    status, _ctype, _body = get(base + "/map.png")
    assert status == 503


def test_frame_served_once_written(server):
    base, frame = server
    png = b"\x89PNG\r\n\x1a\nframe-bytes"
    frame.write_bytes(png)
    status, ctype, body = get(base + "/map.png?t=123")
    assert status == 200 and ctype == "image/png" and body == png


def test_everything_else_is_404(server):
    base, _frame = server
    for path in ("/state.json", "/frames/", "/../config.yaml", "/admin"):
        status, _ctype, _body = get(base + path)
        assert status == 404, path
