import type {Item} from "./api";
export function handoff(
  path: string,
  selection: Item,
  label: string,
  dataset: string,
) {
  sessionStorage.setItem(
    "tradeai.workshop",
    JSON.stringify({ selection, label, dataset }),
  );
  location.assign(path + "?workshop=1");
}
export function incoming() {
  if (!new URLSearchParams(location.search).has("workshop")) return null;
  try {
    return JSON.parse(sessionStorage.getItem("tradeai.workshop") || "null");
  } catch {
    return null;
  }
}
