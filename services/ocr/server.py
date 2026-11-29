"""Internal, single-document OCR service used by the personal Docker deployment."""

import json
import re
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Semaphore

capacity = Semaphore(1)


def run(args):
    return subprocess.run(args, check=True, capture_output=True, timeout=120).stdout.decode()


def recognize(content, pdf):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / ("input.pdf" if pdf else "input.img")
        path.write_bytes(content)
        count = 1
        if pdf:
            info = run(["pdfinfo", str(path)])
            count = int(re.search(r"^Pages:\s+(\d+)", info, re.M)[1])
            if not 1 <= count <= 1500:
                raise ValueError("PDF 页数超过限制")
        pages = []
        for page in range(1, count + 1):
            image = path
            if pdf:
                prefix = str(Path(tmp) / "page")
                run(
                    [
                        "pdftoppm",
                        "-f",
                        str(page),
                        "-l",
                        str(page),
                        "-r",
                        "215",
                        "-scale-to",
                        "3200",
                        "-png",
                        "-singlefile",
                        str(path),
                        prefix,
                    ]
                )
                image = Path(prefix + ".png")
            text = run(["tesseract", str(image), "stdout", "-l", "chi_sim+eng", "--psm", "3"])
            # Tesseract inserts layout spaces between Chinese glyphs. Keep Latin word boundaries.
            text = re.sub(r"(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])", "", text)
            pages.append(text.strip())
        return pages


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, value):
        body = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/health":
            return self.reply(404, {})
        return self.reply(200, {"engine": "tesseract", "languages": ["chi_sim", "eng"]})

    def do_POST(self):
        if self.path != "/recognize":
            return self.reply(404, {})
        size = int(self.headers.get("Content-Length", 0))
        if not 0 < size <= 32 * 1024 * 1024:
            return self.reply(413, {})
        with capacity:
            content = self.rfile.read(size)
            try:
                pages = recognize(content, self.headers.get("Content-Type") == "application/pdf")
            except (subprocess.SubprocessError, ValueError, TypeError, IndexError):
                return self.reply(422, {"detail": "无法读取该图像或 PDF"})
        return self.reply(200, {"engine": "tesseract", "pages": pages})


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8081), Handler).serve_forever()
