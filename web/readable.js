const light = ([r, g, b]) => [r, g, b].map((part) => part / 255).map((part) => (part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4)).reduce((sum, part, index) => sum + part * [0.2126, 0.7152, 0.0722][index], 0);
const over = (top, under) => top.slice(0, 3).map((part, index) => part * top[3] + under[index] * (1 - top[3]));

globalThis.hardToRead = function hardToRead(people) {
  const pen = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const seen = new Map();
  const rgba = (color) => {
    if (seen.has(color)) return seen.get(color);
    pen.clearRect(0, 0, 1, 1);
    pen.fillStyle = color;
    pen.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = pen.getImageData(0, 0, 1, 1).data;
    seen.set(color, [r, g, b, a / 255]);
    return seen.get(color);
  };
  const behind = (element) => {
    if (!element) return [255, 255, 255];
    const own = rgba(getComputedStyle(element).backgroundColor);
    return own[3] === 1 ? own.slice(0, 3) : over(own, behind(element.parentElement));
  };
  const still = document.createElement("style");
  still.textContent = "* { transition: none !important; }";
  document.head.append(still);
  const app = document.querySelector(".app");
  const usual = app.className;
  const texts = [...document.querySelectorAll(".app *")].filter(
    (item) => [...item.childNodes].some((node) => node.nodeType === 3 && node.data.trim()) && item.checkVisibility({ visibilityProperty: true }) && !item.closest(":disabled, .hidden, .skip, option"),
  );
  const found = [];
  for (let color = 0; color < people; color++) {
    app.className = `app person-${color}`;
    for (const item of texts) {
      const style = getComputedStyle(item);
      const back = behind(item);
      const [one, two] = [light(over(rgba(item.closest("svg") ? style.fill : style.color), back)), light(back)].toSorted((a, b) => b - a);
      const ratio = (one + 0.05) / (two + 0.05);
      const size = parseFloat(style.fontSize);
      const isLarge = size >= 24 || (size >= 18.66 && Number(style.fontWeight) >= 700);
      if (ratio < (isLarge ? 3 : 4.5)) found.push(`"${item.textContent.trim().slice(0, 40)}" in color ${color} is ${ratio.toFixed(2)}`);
    }
  }
  app.className = usual;
  still.remove();
  return found;
};
