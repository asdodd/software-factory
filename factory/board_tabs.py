"""The board's extra pages, in the order of the sidebar, and what is added to its own.

To drop one, remove its import, its line and its file.
"""

from factory.board_new_ticket import NEW_TICKET
from factory.board_tab import Extra, Tab
from factory.tab_activity import ACTIVITY

TABS: tuple[Tab, ...] = (ACTIVITY,)

EXTRAS: tuple[Extra, ...] = (NEW_TICKET,)
