// What the privacy page and the terms need from the people running WhoKnows, in one place.
// Anything still in [brackets] shows on the pages as it is, and they say they're a draft until it's all filled in.
// The wording on both pages should be reviewed by a lawyer before the hosted service opens to other people.

export const LEGAL = {
  /** Who runs the hosted service: the two of you, or the company if you form one. */
  operator: "Aadharsh Arunn and Swayam Vinod Sugandhi",
  /** Where people write for questions and deletion requests. */
  contact: "whoknowsagentapp@gmail.com",
  /** Railway's region for the server and its database (the service's Settings). */
  region: "US West (Oregon)",
  /** How long Railway keeps database backups, or "0" while there aren't any. */
  backupDays: "0",
  /** Youngest age allowed: 13 in the US; up to 16 in parts of the EU. */
  minAge: "16",
  /** Most we're liable for, in the terms. */
  liability: "the greater of $50 or what you paid us in the last 12 months",
  /** Whose laws the terms follow. */
  law: "Arizona, USA",
  /** Notice before shutting the service down. */
  noticeDays: "30",
  /** The day these pages went live, or last changed in a way that matters. */
  updated: "December 12, 2026",
};

/** Whether anything above is still a placeholder. */
export const LEGAL_DRAFT = Object.values(LEGAL).some((v) => v.startsWith("["));
