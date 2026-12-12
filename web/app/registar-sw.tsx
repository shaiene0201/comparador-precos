"use client";
import { useEffect } from "react";

export default function RegistarSW() {
  useEffect(() => {
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => { /* sem ajudante: a app funciona na mesma */ });
  }, []);
  return null;
}
