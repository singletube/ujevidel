import { useRef, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  FileSpreadsheet,
  Loader2,
  Upload,
} from 'lucide-react'
import { api } from '../api'
import type { HistoryImportResult } from '../types'

interface HistoryImportCardProps {
  onImported: () => void
}

const MAX_FILE_BYTES = 2_000_000

const MATCH_LABELS: Record<string, string> = {
  imdb: 'IMDb',
  kp: 'Кинопоиск',
  tmdb: 'TMDB',
  title_year: 'название + год',
  title_year_near: 'название, год ±1',
  title: 'название',
  title_near: 'название, близкий год',
  fuzzy_title: 'похожее название',
  none: 'не найден',
}

function actionLabel(action: 'create' | 'update' | 'skip'): string {
  if (action === 'create') return 'новый'
  if (action === 'update') return 'обновит'
  return 'пропуск'
}

function actionClass(action: 'create' | 'update' | 'skip'): string {
  if (action === 'create') return 'bg-emerald-500/15 text-emerald-300'
  if (action === 'update') return 'bg-indigo-500/15 text-indigo-300'
  return 'bg-zinc-800 text-zinc-400'
}

export function HistoryImportCard({ onImported }: HistoryImportCardProps) {
  const [content, setContent] = useState('')
  const [fileName, setFileName] = useState<string | null>(null)
  const [result, setResult] = useState<HistoryImportResult | null>(null)
  const [busy, setBusy] = useState<'preview' | 'import' | null>(null)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(
    null
  )
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const resetResult = () => {
    setResult(null)
    setMessage(null)
  }

  const handleFile = async (file: File | null) => {
    if (!file) return
    resetResult()
    if (file.size > MAX_FILE_BYTES) {
      setMessage({ ok: false, text: 'Файл больше 2 МБ — уменьшите выгрузку.' })
      return
    }
    try {
      const text = await file.text()
      setContent(text)
      setFileName(file.name)
    } catch {
      setMessage({ ok: false, text: 'Не удалось прочитать файл.' })
    }
  }

  const run = async (dryRun: boolean) => {
    const trimmed = content.trim()
    if (!trimmed || busy) return
    setBusy(dryRun ? 'preview' : 'import')
    setMessage(null)
    try {
      const data = dryRun
        ? await api.previewHistoryImport(trimmed)
        : await api.importHistory(trimmed)
      setResult(data)
      if (!dryRun) {
        setMessage({
          ok: true,
          text: `Импорт завершён: новых ${data.imported}, обновлено ${data.updated}.`,
        })
        onImported()
        setContent('')
        setFileName(null)
      }
    } catch (err) {
      setMessage({
        ok: false,
        text: err instanceof Error ? err.message : 'Не удалось обработать файл.',
      })
    } finally {
      setBusy(null)
    }
  }

  const canImport =
    result !== null &&
    result.dry_run &&
    result.imported + result.updated > 0 &&
    busy === null

  return (
    <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-5 space-y-4">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-bold text-white flex items-center gap-2">
          <FileSpreadsheet className="w-4 h-4 text-sky-400" />
          Импорт истории
        </h3>
        <span className="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-sky-500/15 text-sky-300">
          CSV
        </span>
      </div>

      <p className="text-xs text-zinc-400">
        Перенесите просмотры и оценки из Кинопоиска, IMDb или Letterboxd.
        Сначала можно проверить сопоставление — импорт ничего не изменит.
      </p>

      <div className="flex flex-wrap gap-2">
        <input
          ref={fileInputRef}
          type="file"
          accept=".csv,.txt,text/csv,text/plain"
          className="hidden"
          onChange={(e) => {
            void handleFile(e.target.files?.[0] ?? null)
            e.target.value = ''
          }}
        />
        <button
          type="button"
          onClick={() => fileInputRef.current?.click()}
          className="px-3 py-1.5 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-200 text-[11px] font-medium flex items-center gap-1.5"
        >
          <Upload className="w-3.5 h-3.5" />
          Выбрать CSV
        </button>
        {fileName && (
          <span className="text-[11px] text-zinc-500 self-center truncate max-w-[220px]">
            {fileName}
          </span>
        )}
      </div>

      <textarea
        value={content}
        onChange={(e) => {
          setContent(e.target.value)
          setFileName(null)
          resetResult()
        }}
        rows={4}
        placeholder={
          'title,year,status,score,verdict\nМатрица,1999,watched,9,like'
        }
        className="w-full rounded-xl bg-zinc-950 border border-zinc-800 px-3 py-2 text-xs text-white font-mono placeholder:text-zinc-600 focus:outline-none focus:border-sky-500 resize-y"
      />

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => void run(true)}
          disabled={!content.trim() || busy !== null}
          className="px-3.5 py-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-200 text-xs font-semibold disabled:opacity-50 flex items-center gap-1.5"
        >
          {busy === 'preview' ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <CheckCircle2 className="w-3.5 h-3.5" />
          )}
          Проверить
        </button>
        <button
          type="button"
          onClick={() => void run(false)}
          disabled={!content.trim() || busy !== null || (result !== null && !canImport)}
          className="px-3.5 py-2 rounded-xl bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold disabled:opacity-50 flex items-center gap-1.5"
        >
          {busy === 'import' ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Upload className="w-3.5 h-3.5" />
          )}
          Импортировать
        </button>
      </div>

      {message && (
        <p
          className={`text-xs rounded-xl px-3 py-2 border flex items-center gap-1.5 ${
            message.ok
              ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
              : 'bg-red-500/10 border-red-500/30 text-red-300'
          }`}
        >
          {message.ok ? (
            <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
          ) : (
            <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          )}
          {message.text}
        </p>
      )}

      {result && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-center">
            <div className="rounded-2xl bg-zinc-950 border border-zinc-800 p-2.5">
              <div className="text-base font-bold text-white">{result.total}</div>
              <div className="text-[10px] text-zinc-500">строк</div>
            </div>
            <div className="rounded-2xl bg-zinc-950 border border-zinc-800 p-2.5">
              <div className="text-base font-bold text-emerald-300">
                {result.imported}
              </div>
              <div className="text-[10px] text-zinc-500">новых</div>
            </div>
            <div className="rounded-2xl bg-zinc-950 border border-zinc-800 p-2.5">
              <div className="text-base font-bold text-indigo-300">
                {result.updated}
              </div>
              <div className="text-[10px] text-zinc-500">обновится</div>
            </div>
            <div className="rounded-2xl bg-zinc-950 border border-zinc-800 p-2.5">
              <div className="text-base font-bold text-amber-300">
                {result.not_found_count}
              </div>
              <div className="text-[10px] text-zinc-500">не найдено</div>
            </div>
          </div>

          {result.preview.length > 0 && (
            <div className="space-y-1.5">
              <div className="text-[11px] font-semibold text-zinc-300">
                Что будет сделано
              </div>
              {result.preview.slice(0, 8).map((item) => (
                <div
                  key={`${item.line}-${item.title}`}
                  className="flex items-center justify-between gap-2 rounded-xl bg-zinc-950/70 border border-zinc-800 px-3 py-2"
                >
                  <div className="min-w-0">
                    <div className="text-xs text-zinc-200 truncate">
                      {item.matched_title ?? item.title}
                      {item.matched_year ? ` (${item.matched_year})` : ''}
                    </div>
                    <div className="text-[10px] text-zinc-500 truncate">
                      строка {item.line} · {MATCH_LABELS[item.match] ?? item.match}
                      {item.score != null ? ` · ${item.score}/10` : ''}
                    </div>
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded-md text-[10px] font-semibold shrink-0 ${actionClass(item.action)}`}
                  >
                    {actionLabel(item.action)}
                  </span>
                </div>
              ))}
              {result.preview.length > 8 && (
                <div className="text-[10px] text-zinc-500">
                  …и ещё {result.preview.length - 8} строк в отчёте
                </div>
              )}
            </div>
          )}

          {result.not_found.length > 0 && (
            <div className="rounded-xl bg-amber-500/10 border border-amber-500/30 px-3 py-2 space-y-1">
              <div className="text-[11px] font-semibold text-amber-300">
                Не найдено в базе: {result.not_found_count}
              </div>
              {result.not_found.slice(0, 4).map((miss) => (
                <div key={`${miss.line}-${miss.title}`} className="text-[10px] text-amber-200/80">
                  {miss.title}
                  {miss.year ? ` (${miss.year})` : ''} — {miss.reason}
                </div>
              ))}
              {result.not_found_count > 4 && (
                <div className="text-[10px] text-amber-200/60">
                  …и ещё {result.not_found_count - 4}
                </div>
              )}
            </div>
          )}

          {result.errors.length > 0 && (
            <div className="rounded-xl bg-red-500/10 border border-red-500/30 px-3 py-2 space-y-1">
              {result.errors.slice(0, 3).map((error, index) => (
                <div key={index} className="text-[10px] text-red-300">
                  {error}
                </div>
              ))}
            </div>
          )}

          {result.dry_run && (
            <p className="text-[10px] text-zinc-500">
              Это предпросмотр. Нажмите «Импортировать», чтобы сохранить оценки.
            </p>
          )}
        </div>
      )}

      <details className="text-[11px] text-zinc-400">
        <summary className="cursor-pointer text-zinc-500 hover:text-zinc-300">
          Поддерживаемые форматы и колонки
        </summary>
        <div className="pt-2 space-y-1.5">
          <p>
            Подходят выгрузки Кинопоиска, IMDb и Letterboxd, а также свой CSV.
            Нужна колонка названия или внешнего id.
          </p>
          <code className="block rounded-lg bg-zinc-950 border border-zinc-800 px-2 py-1 text-[10px] text-zinc-300">
            title,year,status,score,verdict
          </code>
          <code className="block rounded-lg bg-zinc-950 border border-zinc-800 px-2 py-1 text-[10px] text-zinc-300">
            Const,Title,Year,Your Rating
          </code>
          <p>
            <b>status</b>: watched / watchlist / not_watched. <b>score</b>: 1–10.
            <b> verdict</b>: like / dislike. Если фильма нет в базе, строка
            пропускается и попадает в отчёт.
          </p>
        </div>
      </details>
    </div>
  )
}
