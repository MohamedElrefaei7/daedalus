"""python -m planner: the page, on this computer only."""

import os

from planner.web.app import serve


def main() -> None:
    server = serve(int(os.environ.get("PORT", "0")))
    print(f"Larkhaven trips: http://127.0.0.1:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
