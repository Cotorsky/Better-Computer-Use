"use strict";
const entries = document.querySelectorAll('[role="option"]');
for (const entry of entries) {
  entry.addEventListener("click", () => {
    for (const item of entries) {
      item.setAttribute("aria-selected", String(item === entry));
    }
  });
}
