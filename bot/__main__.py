"""python -m bot"""

from __future__ import annotations

import logging
import sys

from .app import run
from .config import Config


def main() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config = Config.from_env()
    if not config.token:
        sys.exit("Faltou o TELEGRAM_BOT_TOKEN. Copie .env.example para .env e cole o token do @BotFather.")
    run(config)


if __name__ == "__main__":
    main()
