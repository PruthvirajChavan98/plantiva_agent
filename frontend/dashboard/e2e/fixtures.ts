import { test as base, expect } from "@playwright/test";

export interface DashboardFixture {
  dashboardPath: string;
  staffUser: string;
  staffPassword: string;
}

export const test = base.extend<DashboardFixture>({
  dashboardPath: ["/staff/static/index.html", { option: true }],
  staffUser: [
    process.env.E2E_STAFF_USER ?? "staff",
    { option: true },
  ],
  staffPassword: [
    process.env.E2E_STAFF_PASSWORD ??
      "plantiva-dev-password-change-me",
    { option: true },
  ],
});

export { expect };
