const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('desktop', {
  command: (action, value) => ipcRenderer.invoke('desktop:command', action, value),
  onState: (callback) => {
    ipcRenderer.on('desktop:state', (_event, state) => callback(state));
  },
});
