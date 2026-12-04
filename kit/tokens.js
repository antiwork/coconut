// `coconut.palette` reads the six chart colors of the current appearance from the CSS variables of page.css. It runs
// before the page: in the apps (DocumentPage.swift) and in the index.html of a page folder (backend/coconut/page_index.py).
window.coconut = Object.freeze({
  get palette() {
    const style = getComputedStyle(document.documentElement);
    return [1, 2, 3, 4, 5, 6].map(n => style.getPropertyValue("--c" + n).trim());
  }
});
