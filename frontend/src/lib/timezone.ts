// Browsers still report some cities under their former names.
const RENAMED: Record<string, string> = {
  "Asia/Calcutta": "Asia/Kolkata",
  "Asia/Katmandu": "Asia/Kathmandu",
  "Asia/Rangoon": "Asia/Yangon",
  "Asia/Saigon": "Asia/Ho_Chi_Minh",
  "Europe/Kiev": "Europe/Kyiv",
};
const current = (name: string) => RENAMED[name] ?? name;

export const browserTimezone = () => current(Intl.DateTimeFormat().resolvedOptions().timeZone);
export const allTimezones = () =>
  [...new Set(["UTC", ...Intl.supportedValuesOf("timeZone").map(current)])].sort();
export const timezoneName = (name: string) => name.replaceAll("_", " ");

export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function list(words: string[]) {
  return words.length < 2 ? (words[0] ?? "") : `${words.slice(0, -1).join(", ")} and ${words.at(-1)}`;
}

/** Such as "Every day at 07:00" or "Monday and Friday at 08:00 and 18:00". */
export function describeTimes(weekdays: number[], times: string[]) {
  const days = weekdays.length === 7 ? "Every day" : list(weekdays.map((d) => WEEKDAYS[d]));
  return `${days} at ${list(times)}`;
}
