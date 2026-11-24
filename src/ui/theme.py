# The mockup's palette (docs/ui-mockup.html) as a Qt stylesheet. Warm dark
# neutrals, one teal accent, purple for host-side, serif display headings.

BG = "#141311"
PANEL = "#1b1a17"
PANEL2 = "#211f1c"
PANEL3 = "#292723"
BORDER = "#33302a"
BORDER_STRONG = "#6b665a"
TEXT = "#ece7dc"
MUTED = "#a8a294"
FAINT = "#8a8578"
ACCENT = "#3fd0b0"
ACCENT_DIM = "rgba(63,208,176,30)"
GREEN = "#46c98d"
GREEN_DIM = "rgba(70,201,141,33)"
AMBER = "#e8b04b"
AMBER_DIM = "rgba(232,176,75,33)"
RED = "#f07580"
RED_DIM = "rgba(240,117,128,33)"
HOST = "#b48ef2"
HOST_DIM = "rgba(180,142,242,33)"

MONO = '"Cascadia Code", "JetBrains Mono", Menlo, Consolas, monospace'
SERIF = '"Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif'

QSS = f"""
* {{ outline: none; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; font-size: 14px; }}
QLabel {{ background: transparent; }}

QToolTip {{ background: {PANEL3}; color: {TEXT}; border: 1px solid {BORDER}; }}

/* panels */
QWidget[cls="toolbar"] {{ background: {PANEL}; border-bottom: 1px solid {BORDER}; }}
QWidget[cls="sidebar"] {{ background: {PANEL}; border-right: 1px solid {BORDER}; }}
QWidget[cls="statusbar"] {{ background: {PANEL}; border-top: 1px solid {BORDER}; }}
QWidget[cls="composer"] {{ background: {PANEL}; border-top: 1px solid {BORDER}; }}
QLabel[cls="brand"] {{ font-family: {SERIF}; font-size: 17px; font-weight: 650; }}
QLabel[cls="sidehead"] {{ font-family: {SERIF}; font-size: 13px; font-weight: 700;
  color: {MUTED}; text-transform: uppercase; letter-spacing: 1px; }}
QLabel[cls="meta"] {{ color: {FAINT}; font-size: 11px; }}
QLabel[cls="muted"] {{ color: {MUTED}; }}
QLabel[cls="sys"] {{ color: {FAINT}; font-size: 13px; }}
QLabel[cls="warn"] {{ color: {AMBER}; }}

/* buttons */
QPushButton {{ background: transparent; border: 1px solid {BORDER}; border-radius: 8px;
  padding: 6px 12px; color: {TEXT}; }}
QPushButton:hover {{ background: {PANEL3}; }}
QPushButton:focus {{ border: 2px solid {ACCENT}; }}
QPushButton:disabled {{ color: {FAINT}; }}
QPushButton[cls="primary"] {{ background: {ACCENT}; color: #06231c; font-weight: 650;
  border: none; padding: 8px 18px; }}
QPushButton[cls="primary"]:hover {{ background: #5adcbf; }}
QPushButton[cls="primary"]:disabled {{ background: {PANEL3}; color: {FAINT}; }}
QPushButton[cls="newchat"] {{ background: {ACCENT_DIM}; color: {ACCENT}; font-weight: 600;
  border: 1px solid rgba(63,208,176,64); }}
QPushButton[cls="flat"] {{ border: none; color: {MUTED}; padding: 4px 8px; }}
QPushButton[cls="flat"]:hover {{ background: {PANEL3}; color: {TEXT}; }}
QPushButton[cls="stop"] {{ color: {RED}; border: 1px solid rgba(240,117,128,115);
  border-radius: 7px; padding: 1px 9px; font-size: 12px; font-weight: 700; }}
QPushButton[cls="stop"]:hover {{ background: {RED_DIM}; }}
QPushButton[cls="danger"] {{ border: 1px solid {BORDER}; color: {MUTED}; }}
QPushButton[cls="danger"]:hover {{ border-color: {RED}; color: {RED}; }}
QPushButton[cls="link"] {{ border: none; color: {ACCENT}; text-decoration: underline; padding: 0; }}

/* inputs */
QLineEdit, QSpinBox, QComboBox {{ background: {PANEL3}; border: 1px solid {BORDER};
  border-radius: 8px; padding: 7px 10px; color: {TEXT}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border: 1px solid rgba(63,208,176,115); }}
QLineEdit:disabled {{ color: {FAINT}; }}
QPlainTextEdit[cls="composer-input"] {{ background: {PANEL3}; border: 1px solid {BORDER};
  border-radius: 8px; padding: 3px 6px; color: {TEXT}; }}
QPlainTextEdit[cls="composer-input"]:focus {{ border: 1px solid rgba(63,208,176,115); }}
QPlainTextEdit[cls="composer-input"]:disabled {{ color: {FAINT}; }}
QComboBox QAbstractItemView {{ background: {PANEL3}; color: {TEXT};
  selection-background-color: {ACCENT_DIM}; selection-color: {ACCENT}; border: 1px solid {BORDER}; }}

/* lists */
QListWidget {{ background: transparent; border: none; }}
QListWidget::item {{ padding: 8px 10px; border-radius: 8px; }}
QListWidget::item:hover {{ background: {PANEL2}; }}
QListWidget::item:selected {{ background: {ACCENT_DIM}; color: {ACCENT}; }}

/* transcript */
QScrollArea {{ background: {BG}; border: none; }}
QWidget[cls="transcript"] {{ background: {BG}; }}
QLabel[cls="role"] {{ color: {FAINT}; font-size: 11px; font-weight: 700; letter-spacing: 1px; }}
QLabel[cls="bubble-user"] {{ background: {PANEL3}; border: 1px solid {BORDER}; border-radius: 14px;
  padding: 9px 14px; }}
QFrame[cls="chip"] {{ background: {PANEL2}; border: 1px solid {BORDER_STRONG}; border-radius: 10px; }}
QFrame[cls="tribunal"] {{ background: {PANEL2}; border: 1px solid rgba(63,208,176,77); border-radius: 12px; }}
QToolButton {{ background: transparent; border: none; color: {TEXT}; padding: 6px 10px; }}
QToolButton:hover {{ color: {ACCENT}; }}
QPlainTextEdit[cls="code"] {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 8px;
  padding: 6px; color: {TEXT}; font-family: {MONO}; font-size: 13px; }}
QPlainTextEdit[cls="log"] {{ background: #0d0c0a; border: none; color: {MUTED};
  font-family: {MONO}; font-size: 12px; }}

/* dialogs */
QLabel[cls="h2"] {{ font-family: {SERIF}; font-size: 17px; font-weight: 700; }}
QLabel[cls="setsec"] {{ font-family: {SERIF}; font-size: 13px; font-weight: 700;
  color: {MUTED}; text-transform: uppercase; letter-spacing: 1px; }}
QFrame[cls="card"] {{ background: {PANEL2}; border: 1px solid {BORDER}; border-radius: 10px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {PANEL3}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {PANEL3}; border-radius: 5px; min-width: 30px; }}
"""


def badge(text: str, color: str, dim: str) -> str:
    """Rich-text pill badge for QLabel."""
    return (f'<span style="color:{color}; background:{dim}; font-size:11px; font-weight:700;'
            f' padding:2px 7px; border-radius:20px;">{text}</span>')
