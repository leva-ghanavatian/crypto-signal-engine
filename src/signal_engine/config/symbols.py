import yaml

from signal_engine.config.settings import PROJECT_ROOT
from signal_engine.storage.symbol_repository import SymbolRepository


def seed_symbols(path=PROJECT_ROOT / "configs" / "symbols.yaml") -> int:
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    repo, exchange, count = SymbolRepository(), cfg["exchange"], 0
    for group, active, note in (("active", True, None),
                                ("caution", True, "caution"),
                                ("inactive", False, None)):
        for symbol in dict.fromkeys(cfg.get(group) or []):     # de-duplicates, keeps order
            repo.upsert(exchange, symbol, active, note)
            count += 1
    return count