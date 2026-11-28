export const DEMO_USERS = [
  { username: "gc.sharma", displayName: "General Counsel", detail: "All legal collections and matters" },
  { username: "adv.rao", displayName: "Corporate Counsel — Falcon", detail: "Corporate · MTR-017" },
  { username: "adv.nair", displayName: "Corporate Counsel — Meridian", detail: "Corporate · MTR-031" },
  { username: "adv.khan", displayName: "Litigation Counsel — Meridian + NovaGen", detail: "Litigation · MTR-031, MTR-044" },
  { username: "adv.iyer", displayName: "Litigation Counsel — NovaGen", detail: "Litigation · MTR-044" },
  { username: "comp.deshpande", displayName: "Compliance Officer — Harbor", detail: "Compliance · MTR-023" },
  { username: "comp.bose", displayName: "Compliance Officer — General", detail: "Compliance · no assigned matters" },
  { username: "para.sneha", displayName: "Paralegal — Falcon", detail: "Paralegal · MTR-017" }
] as const;

export const DEMO_USERNAMES = new Set<string>(DEMO_USERS.map((user) => user.username));
