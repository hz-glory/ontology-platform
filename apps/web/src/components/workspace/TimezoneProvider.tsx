"use client";

import { createContext, useContext, type ReactNode } from "react";

const TimezoneContext = createContext<string>("UTC");

/** Tenant timezone resolved by the server layout and shared with client cells. */
export function TimezoneProvider({
  timezone,
  children,
}: {
  timezone: string;
  children: ReactNode;
}) {
  return <TimezoneContext.Provider value={timezone}>{children}</TimezoneContext.Provider>;
}

export function useTimezone(): string {
  return useContext(TimezoneContext);
}