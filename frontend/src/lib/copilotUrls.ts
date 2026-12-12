import patterns from "../../../saw/data/copilot_urls.json" with { type: "json" };

// Shared with prompt generation. Inside quotes, "!" can be part of the address.
// Match whole known URLs (including spaces in file names), taking the longest first.
export function copilotUrls(prompt: string, known: string[]): Set<string> {
  const urls = new Set<string>();
  if (!known.length) return urls;
  const literal = [...new Set(known)].sort((a, b) => b.length - a.length)
    .map(url => url.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  const tokens = new RegExp(Object.values(patterns).join("|").replace(/URL/g, () => literal), "g");
  for (const match of prompt.matchAll(tokens)) {
    const url = match.slice(1).find(Boolean);
    if (url) urls.add(url);
  }
  return urls;
}
