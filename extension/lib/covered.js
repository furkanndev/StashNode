// Some sites keep a picture where the pointer cannot see it (an inert box, or a layer that takes
// the pointer). Look inside what the pointer does see, but only in boxes about the picture's size:
// as wide as it, and at most half as tall again (a card with a caption).
(() => {
  function findCoveredMedia(stack, x, y) {
    for (const element of stack) {
      const outer = element.getBoundingClientRect();
      const found = [...element.querySelectorAll("img")].find((image) => {
        const box = image.getBoundingClientRect();
        const under = x >= box.left && x <= box.right && y >= box.top && y <= box.bottom;
        return under && outer.width <= box.width * 1.2 && outer.height <= box.height * 1.5;
      });
      if (found) return found;
    }
    return null;
  }

  globalThis.findCoveredMedia = findCoveredMedia;
  if (typeof module !== "undefined") module.exports = { findCoveredMedia };
})();
