import React, { useRef, useState } from 'react';
import { API } from '../../services/api';

const labels = {
  poll_import_cell_invalid: 'Hücrede formül veya geçersiz veri tipi var.',
  poll_import_poll_invalid: 'Soru veya seçenekler geçersiz (2–6 farklı seçenek gerekli).',
  poll_import_xlsx_required: 'Yalnızca .xlsx dosyası yükleyebilirsiniz.',
  poll_import_file_too_large: 'Dosya 1 MB sınırını aşıyor.',
  poll_import_header_invalid: 'Sütun başlıkları şablona uygun değil.',
  poll_import_row_limit: 'En fazla 100 anket satırı yükleyebilirsiniz.',
  poll_import_xlsx_invalid: 'Excel dosyası okunamadı.',
  poll_import_busy: 'Sunucu şu anda başka Excel dosyalarını işliyor. Biraz sonra yeniden deneyin.',
  poll_import_xlsx_resource_limit: 'Excel dosyasının açılmış içeriği güvenlik sınırlarını aşıyor.',
  poll_import_validation_failed: 'Dosya kaydetme öncesinde yeniden doğrulandı ve hatalar bulundu.',
};

async function upload(file, token, action, mode, title) {
  const body = new FormData();
  body.append('file', file);
  if (mode === 'form' && action === 'commit') body.append('title', title.trim());
  const route = mode === 'form' ? '/surveys/import/' : '/polls/import/';
  const response = await fetch(API + route + action, {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + token },
    body,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(typeof data.detail === 'string'
      ? data.detail : data.detail?.code || 'import_failed');
    error.rows = data.detail?.errors || [];
    throw error;
  }
  return data;
}

export default function PollExcelImport({ token, onImported }) {
  const [file, setFile] = useState(null);
  const [mode, setMode] = useState('live');
  const [title, setTitle] = useState('');
  const [savedFormId, setSavedFormId] = useState('');
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(0);
  const picker = useRef(null);
  const inFlight = useRef(false);

  function choose(event) {
    if (inFlight.current) return;
    setFile(event.target.files?.[0] || null);
    setPreview(null);
    setError('');
    setSaved(0);
    setSavedFormId('');
  }

  async function perform(action) {
    if (!file || !token || inFlight.current ||
        (action === 'commit' && (!preview?.can_commit || (mode === 'form' && !title.trim())))) return;
    inFlight.current = true;
    setBusy(true);
    setError('');
    try {
      const data = await upload(file, token, action, mode, title);
      if (action === 'preview') setPreview(data);
      else {
        setSaved(data.imported_count);
        setSavedFormId(mode === 'form' ? data.form_id : '');
        setPreview(null);
        setFile(null);
        if (picker.current) picker.current.value = '';
        setError('');
        // Refresh failure does not undo a successfully committed transaction.
        if (mode === 'live') {
          try { await onImported?.(); }
          catch { setError('Anketler kaydedildi ancak liste yenilenemedi. Sayfayı yenileyebilirsiniz.'); }
        }
      }
    } catch (reason) {
      const validationFailed = reason.message === 'poll_import_validation_failed';
      setError(labels[reason.message] ||
        (action === 'commit'
          ? 'Kaydetme sonucu doğrulanamadı. Aynı dosyayla güvenle tekrar deneyebilirsiniz.'
          : 'Excel işlemi tamamlanamadı.'));
      if (action === 'commit' && validationFailed) {
        setPreview(previous => previous
          ? { ...previous, can_commit: false,
              errors: reason.rows?.length ? reason.rows : previous.errors }
          : null);
      }
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  return <section className="qb-poll-host__excel" aria-label="Excel anket içe aktarma">
    <h3>Excel'den anket yükle</h3>
    <p>İlk çalışma sayfası; Soru, Seçenek1–Seçenek6 sütunları. En fazla 100 soru, 1 MB.</p>
    <label>Yükleme biçimi
      <select value={mode} disabled={busy} onChange={event => {
        setMode(event.target.value); setPreview(null); setSaved(0); setSavedFormId('');
      }}>
        <option value="live">Her soru ayrı canlı anket</option>
        <option value="form">Tüm sorular tek anket formu</option>
      </select>
    </label>
    {mode === 'form' && <label>Form başlığı
      <input value={title} maxLength={160} disabled={busy}
        onChange={event => { setTitle(event.target.value); setPreview(null); }}
        placeholder="Örn. Etkinlik değerlendirme anketi" />
    </label>}
    <label>Excel dosyası
      <input ref={picker} type="file" accept=".xlsx" onChange={choose} disabled={busy} />
    </label>
    <button type="button" disabled={!file || busy} onClick={() => perform('preview')}>
      {busy ? 'İşleniyor…' : 'Dosyayı önizle'}
    </button>
    {error && <p role="alert" className="qb-poll-host__error">{error}</p>}
    {preview && <div aria-label="Excel önizleme sonucu">
      <p role="status">{preview.count} geçerli {mode === 'form' ? 'soru' : 'anket'} · {preview.error_count} hatalı satır</p>
      {preview.errors.length > 0 && <ul>{preview.errors.map(item =>
        <li key={item.row}>Satır {item.row}: {labels[item.code] || item.code}</li>)}</ul>}
      <ol>{preview.items.map(item =>
        <li key={item.row}><strong>{item.question}</strong>
          <span> ({item.options.join(' / ')})</span>
        </li>)}</ol>
      <button type="button" disabled={!preview.can_commit || busy || (mode === 'form' && !title.trim())}
        onClick={() => perform('commit')}>
        {mode === 'form' ? preview.count + ' soruluk formu kaydet' : 'Doğrulanan ' + preview.count + ' anketi toplu kaydet'}
      </button>
      {!preview.can_commit && <p>Hatalar düzeltilmeden hiçbir kayıt oluşturulamaz.</p>}
    </div>}
    {saved > 0 && <p role="status">{mode === 'form'
      ? saved + ' soruluk tek anket formu kaydedildi veya önceki kayıt doğrulandı. Form kimliği: ' + savedFormId
      : saved + ' anket kaydedildi veya önceki kayıt doğrulandı. Hazır anket listesinden seçebilirsiniz.'}</p>}
  </section>;
}
