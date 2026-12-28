/** Marks the words of `after` that are not in `before`, by longest common subsequence. */
export function wordDiff(before: string, after: string): { text: string; added: boolean }[] {
  const a = before.split(/\s+/).filter(Boolean);
  const b = after.split(/\s+/).filter(Boolean);
  const same = (i: number, j: number) => a[i].toLowerCase() === b[j].toLowerCase();
  const lengths = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--)
    for (let j = b.length - 1; j >= 0; j--)
      lengths[i][j] = same(i, j) ? lengths[i + 1][j + 1] + 1 : Math.max(lengths[i + 1][j], lengths[i][j + 1]);
  const out: { text: string; added: boolean }[] = [];
  const push = (text: string, added: boolean) => {
    const last = out.at(-1);
    if (last?.added === added) last.text += ` ${text}`;
    else out.push({ text, added });
  };
  let i = 0;
  for (let j = 0; j < b.length; ) {
    if (i < a.length && same(i, j)) {
      push(b[j++], false);
      i++;
    } else if (i < a.length && lengths[i + 1][j] >= lengths[i][j + 1]) i++;
    else push(b[j++], true);
  }
  return out;
}
