"""Local entrypoint for Lexis i+1."""

import os

from tutor.web import create_app


def main() -> None:
    app = create_app()
    port = int(os.environ.get("PORT", "5000"))
    host = os.environ.get("HOST", "127.0.0.1")
    app.run(host=host, port=port, debug=False)


if __name__ == "__main__":
    main()
