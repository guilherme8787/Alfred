// Ponte mínima para o renderer: nada de Node, nada de token. Cada função vira
// um invoke de canal fixo; o processo principal valida remetente e rota.
import { contextBridge, ipcRenderer } from "electron";

type Ouvinte = (dados: any) => void;

function ouvir(canal: string, f: Ouvinte): () => void {
  const h = (_e: unknown, d: any) => f(d);
  ipcRenderer.on(canal, h);
  return () => ipcRenderer.removeListener(canal, h);
}

contextBridge.exposeInMainWorld("alfred", {
  pedir: (metodo: string, rota: string, corpo?: unknown) => ipcRenderer.invoke("alfred:pedir", metodo, rota, corpo),
  estado: () => ipcRenderer.invoke("app:estado"),
  reiniciar: (forcar = false) => ipcRenderer.invoke("app:reiniciar", forcar),
  sair: (forcar = false) => ipcRenderer.invoke("app:sair", forcar),
  esconder: () => ipcRenderer.invoke("app:esconder"),
  copiarToken: () => ipcRenderer.invoke("app:token:copiar"),
  endereco: () => ipcRenderer.invoke("app:endereco"),
  definirChave: (nome: string, valor: string) => ipcRenderer.invoke("app:chaves:definir", nome, valor),
  autostart: (ligar: boolean) => ipcRenderer.invoke("app:autostart", ligar),
  restaurarBackup: (arquivo: string, forcar = false) => ipcRenderer.invoke("app:backup:restaurar", arquivo, forcar),
  importarBackup: () => ipcRenderer.invoke("app:backup:importar"),
  abrirPastaBackups: () => ipcRenderer.invoke("app:backup:pasta"),
  copiar: (texto: string) => ipcRenderer.invoke("app:copiar", texto),
  abrirLink: (url: string) => ipcRenderer.invoke("app:abrirLink", url),
  registro: () => ipcRenderer.invoke("app:registro"),
  escolher: (tipo: "arquivo" | "diretorio") => ipcRenderer.invoke("app:escolher", tipo),
  verificarAtualizacao: () => ipcRenderer.invoke("app:atualizacao:verificar"),
  instalarAtualizacao: () => ipcRenderer.invoke("app:atualizacao:instalar"),
  aoEvento: (f: Ouvinte) => ouvir("app:evento", f),
  aoSidecar: (f: Ouvinte) => ouvir("app:sidecar", f),
  aoNavegar: (f: Ouvinte) => ouvir("app:navegar", f),
  aoAtualizacao: (f: Ouvinte) => ouvir("app:atualizacao", f),
});
