"""Test Factory: says beside the board's title that this factory goes by labels of its own."""

import json

from factory.board_tab import WHOLE_BOARD, Extra, Source
from factory.config import load_config
from factory.services import label_set


def _labels(source: Source, now: float) -> str:
    labels = label_set(load_config(source.config))
    return json.dumps("" if labels.real else labels.name)


EXTRA = Extra(
    area=WHOLE_BOARD,
    page="board",
    views={"label-set": _labels},
    style="""
.test-factory { padding: 2px 10px; border: 1px solid var(--needs); border-radius: 999px; color: var(--needs);
  font-size: 13px; }
""",
    script="""
look("label-set").then((text) => {
  const name = JSON.parse(text || '""');
  if (!name) return;
  document.querySelector("header h1").after(make("span", {className: "test-factory",
    textContent: `Test Factory: ${name}`, title: `It only sees tickets labelled ${name}-ready`}));
});
""",
)
