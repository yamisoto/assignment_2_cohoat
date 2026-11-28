export const SESSION_COOKIE = "counselbot_session";

export function cookieOptions(expiresIn: number, environment = process.env.NODE_ENV) {
  const bounded = Number.isFinite(expiresIn) ? Math.max(1, Math.min(900, Math.floor(expiresIn))) : 300;
  return { httpOnly: true, sameSite: "strict" as const, secure: environment === "production", path: "/", maxAge: bounded };
}

export function expiredCookieOptions(environment = process.env.NODE_ENV) {
  return { ...cookieOptions(1, environment), maxAge: 0, expires: new Date(0) };
}
