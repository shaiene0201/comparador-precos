"use client";

// Faz a seta "voltar" do celular fechar o que estiver aberto (detalhe, formulario, aba)
// em vez de sair do aplicativo. Cada coisa aberta conta como um passo no historico.

import { useEffect, useRef } from "react";

const pilha: (() => void)[] = [];
let ignorar = 0;
let aRecuar = 0;
let ouvinte = false;

function instalar() {
  if (ouvinte || typeof window === "undefined") return;
  ouvinte = true;
  window.addEventListener("popstate", () => {
    if (ignorar > 0) { ignorar--; return; }
    const fechar = pilha.pop();
    if (fechar) fechar();
  });
}

export function useVoltar(ativo: boolean, fechar: () => void) {
  const ref = useRef(fechar);
  ref.current = fechar;

  useEffect(() => {
    if (!ativo) return;
    instalar();
    const entrada = () => ref.current();
    pilha.push(entrada);
    window.history.pushState({ comparador: true }, "");
    return () => {
      const i = pilha.lastIndexOf(entrada);
      if (i < 0) return; // ja foi fechado pela seta
      // fechado por um botao do app: tirar o passo do historico sem fechar mais nada
      pilha.splice(i, 1);
      aRecuar++;
      queueMicrotask(() => {
        if (aRecuar > 0) {
          const n = aRecuar;
          aRecuar = 0;
          ignorar++;
          window.history.go(-n);
        }
      });
    };
  }, [ativo]);
}
