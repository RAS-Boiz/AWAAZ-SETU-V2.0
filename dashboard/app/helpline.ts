// The phone line for filing a complaint: call it, or give a missed call and the agent calls back.
// NEXT_PUBLIC_HELPLINE_NUMBER (set at build time) overrides it.
export const HELPLINE = process.env.NEXT_PUBLIC_HELPLINE_NUMBER || "080 6427 1808";
export const HELPLINE_TEL = `tel:${HELPLINE.replace(/[^\d+]/g, "")}`;
