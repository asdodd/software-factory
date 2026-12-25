"""The board's extra pages, in the order of the sidebar. To drop one, remove its import, its line and its file."""

from factory.board_tab import Tab
from factory.tab_activity import ACTIVITY

TABS: tuple[Tab, ...] = (ACTIVITY,)
