/** Map a web path from the server (event links) to the app's route. */
export function appRoute(link: string | null | undefined): string | null {
  if (!link) return null;
  const tx = /^\/transactions\/(\d+)/.exec(link);
  if (tx) return `/tx/${tx[1]}`;
  if (link === "/goals") return "/budgets?tab=goals";
  return link;
}

/** The pages the search screen can jump to. */
export const PAGES: [string, string][] = [
  ["Overview", "/"],
  ["Transactions", "/transactions"],
  ["Uncategorised transactions", "/transactions?q=is:uncategorized"],
  ["Accounts", "/accounts"],
  ["Budgets", "/budgets"],
  ["Savings goals", "/budgets?tab=goals"],
  ["Subscriptions", "/subscriptions"],
  ["Reports", "/reports"],
  ["Rules", "/rules"],
  ["Import a statement", "/import"],
  ["Bank connections", "/settings/banks"],
  ["Categories & tags", "/settings/categories"],
  ["Notification channels", "/settings/notifications"],
  ["API tokens", "/settings/tokens"],
  ["Activity log", "/settings/activity"],
  ["Settings", "/settings"],
];
