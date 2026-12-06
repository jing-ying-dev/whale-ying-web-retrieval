"""让 `py -3 -m whale_retrieval` 能跑（入口在 cli.main）。"""

from .cli import main

raise SystemExit(main())
