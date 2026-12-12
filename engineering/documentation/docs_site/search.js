const input = document.querySelector("#query");
const results = document.querySelector("#results");
const prefix = document.body.dataset.root;

input.addEventListener("input", () => {
  results.replaceChildren();
  const terms = input.value.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return;
  let count = 0;
  for (const page of window.xplatPages) {
    const haystack = (page.title + " " + page.text).toLocaleLowerCase();
    if (!terms.every(term => haystack.includes(term))) continue;
    const link = document.createElement("a");
    link.href = prefix + "/" + page.url;
    link.textContent = page.title + " · " + page.path;
    const item = document.createElement("li");
    item.append(link);
    results.append(item);
    if (++count === 20) break;
  }
  if (!count) {
    const message = document.createElement("li");
    message.textContent = "没有匹配的页面";
    results.append(message);
  }
});
