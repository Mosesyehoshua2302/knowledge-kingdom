import { createContext, useContext, type ReactNode } from "react";
import { useStore } from "zustand";
import type { AppActions, AppState, AppStore } from "./store";

const Ctx = createContext<AppStore | null>(null);

export function StoreProvider({ store, children }: { store: AppStore; children: ReactNode }) {
  return <Ctx.Provider value={store}>{children}</Ctx.Provider>;
}

export function useApp<T>(selector: (state: AppState & AppActions) => T): T {
  const store = useContext(Ctx);
  if (!store) throw new Error("useApp needs a StoreProvider");
  return useStore(store, selector);
}

export function useAppStore(): AppStore {
  const store = useContext(Ctx);
  if (!store) throw new Error("useAppStore needs a StoreProvider");
  return store;
}
