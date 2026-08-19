import pandas as pd
from typing import Dict, List, Optional, Generator


class BarReplay:
    def __init__(self, df: pd.DataFrame):
        self.df = df.sort_values("timestamp").reset_index(drop=True)
        self.index = -1
        self.total = len(self.df)

    def reset(self):
        self.index = -1

    def next(self) -> Optional[Dict]:
        self.index += 1
        if self.index >= self.total:
            return None
        return self.df.iloc[self.index].to_dict()

    def prev(self) -> Optional[Dict]:
        if self.index <= 0:
            return None
        self.index -= 1
        return self.df.iloc[self.index].to_dict()

    def current(self) -> Optional[Dict]:
        if 0 <= self.index < self.total:
            return self.df.iloc[self.index].to_dict()
        return None

    def go_to(self, index: int) -> Optional[Dict]:
        if 0 <= index < self.total:
            self.index = index
            return self.df.iloc[self.index].to_dict()
        return None

    def walk_forward(self) -> Generator[Dict, None, None]:
        for i in range(self.total):
            self.index = i
            yield self.df.iloc[i].to_dict()

    @property
    def progress(self) -> float:
        return (self.index + 1) / self.total * 100 if self.total > 0 else 0

    @property
    def is_done(self) -> bool:
        return self.index >= self.total - 1

    def get_history(self, bars: int = 100) -> pd.DataFrame:
        start = max(0, self.index - bars + 1)
        return self.df.iloc[start:self.index + 1].copy()
