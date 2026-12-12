"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { Role, Session } from "./types";

export function useSession() {
  return useQuery({ queryKey: ["session"], queryFn: () => api<Session>("/auth/me"), staleTime: 60_000 });
}

export const can = {
  operate: (r?: Role) => r === "owner" || r === "admin" || r === "growth_lead",
  administer: (r?: Role) => r === "owner" || r === "admin",
};
