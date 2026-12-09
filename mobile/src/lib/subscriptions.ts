export const INTERVAL: Record<string, string> = { week: "weekly", month: "monthly", quarter: "quarterly", halfyear: "every 6 months", year: "yearly" };
export const INTERVAL_OPTIONS = Object.entries(INTERVAL).map(([value, label]) => ({ value, label }));
