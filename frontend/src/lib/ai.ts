// Which signals come from the AI engine: ATDE reads firewall and network logs, WEB watches visitors to the shop.
const AI_CODES = new Set(["ATDE", "WEB"]);
export const isAiCode = (code: string) => AI_CODES.has(code);
