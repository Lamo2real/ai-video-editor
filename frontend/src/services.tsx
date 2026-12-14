import { createContext, useContext } from "react";
import type { Api } from "./api/types";
import type { Auth } from "./auth/cognito";

export type Services = { api: Api; auth: Auth };

export const ServicesContext = createContext<Services | null>(null);

export function useServices() {
  const s = useContext(ServicesContext);
  if (!s) throw new Error("Services missing");
  return s;
}

export function errorMessage(e: unknown) {
  return e instanceof Error ? e.message : "Something went wrong. Try again.";
}
