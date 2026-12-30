import { useCallback, useState } from 'react';
import { api } from '../../api';

export interface ExportState {
  busy: boolean;
  error: string | null;
  message: string | null;
  download: (hours: number) => Promise<void>;
}

function isoWindow(hours: number): { start: string; end: string } {
  const end = new Date();
  const start = new Date(end.getTime() - hours * 3600 * 1000);
  return { start: start.toISOString(), end: end.toISOString() };
}

/** 参考解：按流读取 NDJSON（后端分批流式返回），逐块统计并在结束时生成下载文件。 */
export function useExport(vehicleId: number | null): ExportState {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const download = useCallback(
    async (hours: number) => {
      if (!vehicleId) return;
      setBusy(true);
      setError(null);
      setMessage(null);
      try {
        const { start, end } = isoWindow(hours);
        const response = await api.exportFetch(vehicleId, start, end);
        const reader = response.body?.getReader();
        if (!reader) throw new Error('当前浏览器不支持流式读取');
        const decoder = new TextDecoder();
        const chunks: Uint8Array[] = [];
        let bytes = 0;
        let lines = 0;
        let tail = '';
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          if (!value) continue;
          chunks.push(value);
          bytes += value.byteLength;
          const text = tail + decoder.decode(value, { stream: true });
          lines += text.split('\n').length - 1;
          tail = text.slice(text.lastIndexOf('\n') + 1);
          setMessage(`正在导出：已读取 ${lines} 行 / ${bytes} 字节`);
        }
        const blob = new Blob(chunks as BlobPart[], { type: 'application/x-ndjson' });
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = `trajectory-${vehicleId}.ndjson`;
        link.click();
        URL.revokeObjectURL(link.href);
        setMessage(`已导出 ${lines} 行 / ${bytes} 字节`);
      } catch (exc: unknown) {
        setError(exc instanceof Error ? exc.message : '导出失败');
      } finally {
        setBusy(false);
      }
    },
    [vehicleId],
  );

  return { busy, error, message, download };
}
