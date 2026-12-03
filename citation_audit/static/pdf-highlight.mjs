// Match complete passages only; normalize layout whitespace and Unicode ligatures.
export function normalizePassage(text) {
  return text.normalize("NFKC").replace(/\u00ad/g, "").replace(/\s+/gu, "").trim();
}

export function matchTextItems(items, quote) {
  const target = normalizePassage(quote);
  if (!target || target.length < 8) return [];
  let text = "";
  const positions = [];
  for (const [index, item] of items.entries()) {
    if (typeof item.str !== "string") continue;
    let offset = 0;
    for (const character of item.str) {
      const part = normalizePassage(character);
      for (let i = 0; i < part.length; i++) {
        positions.push({ index, start: offset, end: offset + character.length });
      }
      text += part;
      offset += character.length;
    }
  }
  const start = text.indexOf(target);
  // Repeated identical text has no uniquely established location.
  if (start < 0 || text.indexOf(target, start + 1) >= 0) return [];
  const matches = [];
  for (const position of positions.slice(start, start + target.length)) {
    const previous = matches.at(-1);
    if (previous?.index === position.index) previous.end = position.end;
    else matches.push({ ...position });
  }
  return matches;
}

export function bboxRectangle(bbox, viewport, viewBox, dimensions = {}) {
  if (!Array.isArray(bbox) || bbox.length !== 4 || !bbox.every(Number.isFinite)) return null;
  const [left, bottom, right, top] = viewBox;
  if ((!dimensions.width || !dimensions.height) && (left !== 0 || bottom !== 0)) return null;
  const width = dimensions.width || right - left;
  const height = dimensions.height || top - bottom;
  // Crop/MediaBox disagreement lacks enough provenance for coordinate highlighting.
  if (Math.abs(width - (right - left)) > 1 || Math.abs(height - (top - bottom)) > 1) return null;
  const rotation = (viewport.rotation || 0) % 360;
  const rotated = rotation === 90 || rotation === 270;
  const [x0, y0, x1, y1] = bbox;
  if (x0 < 0 || y0 < 0 || x1 <= x0 || y1 <= y0 ||
      x1 > (rotated ? height : width) + 1 || y1 > (rotated ? width : height) + 1) return null;
  // Poppler rotates coordinates but keeps unrotated page dimensions.
  const toPdfPoint = (x, y) => {
    if (rotation === 90) return [left + y, bottom + x];
    if (rotation === 180) return [left + width - x, bottom + y];
    if (rotation === 270) return [left + width - y, bottom + height - x];
    return [left + x, bottom + height - y];
  };
  return [...viewport.convertToViewportPoint(...toPdfPoint(x0, y0)),
    ...viewport.convertToViewportPoint(...toPdfPoint(x1, y1))];
}
