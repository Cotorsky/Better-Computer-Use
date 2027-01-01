"""Unmodified standard Qt widgets for the isolated accessibility experiment.

No application-side command handler, bridge, special accessibility properties,
event filter, network, automation imports, or state-export channel.
"""

import sys


def main():
    sys.path.insert(0, sys.argv[1])
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (QApplication, QCheckBox, QLabel, QLineEdit, QListWidget,
                                   QScrollArea, QVBoxLayout, QWidget)

    app = QApplication([])
    window = QWidget()
    window.setWindowTitle("Display preferences")
    window.setAttribute(Qt.WA_ShowWithoutActivating)
    layout = QVBoxLayout(window)
    layout.addWidget(QCheckBox("Show outline"))
    edit = QLineEdit("Original")
    if sys.argv[2] == "selection":
        edit.setSelection(1, 3)
    elif sys.argv[2] == "middle":
        edit.setCursorPosition(2)
    layout.addWidget(edit)
    items = QListWidget()
    items.addItems([f"Example {index:02d}" for index in range(40)])
    items.setCurrentRow(0)
    layout.addWidget(items)
    area = QScrollArea()
    area.setWidget(QLabel("\n".join(f"Line {index}" for index in range(50))))
    layout.addWidget(area)
    window.resize(320, 480)
    window.move(120, 120)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
