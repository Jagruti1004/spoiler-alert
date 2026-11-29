"use client";

// The app's single game store, wired to the real API, plus a typed React hook.
import { useStore } from "zustand";
import { api } from "./api";
import { createGameStore, type GameState } from "./store";

export const gameStore = createGameStore({ api });

export function useGame<T>(selector: (s: GameState) => T): T {
  return useStore(gameStore, selector);
}
