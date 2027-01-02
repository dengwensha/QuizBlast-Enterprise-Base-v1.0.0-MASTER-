import React from 'react';

export default function PollResultSummary({ result, prefix = 'poll' }) {
  return <>
    <h3 className="qb-poll-host__result-question">{result.question}</h3>
    <div className="qb-poll-host__metrics">
      <div><strong data-testid={prefix + '-total-votes'}>{result.total_votes}</strong><small>Geçerli oy</small></div>
      <div><strong data-testid={prefix + '-registered'}>{result.registered_participants}</strong><small>Kayıtlı katılımcı</small></div>
      <div><strong>{result.registered_participants > 0 ? result.response_rate_percent + '%' : '—'}</strong><small>Yanıt oranı</small></div>
    </div>
    <p className="qb-poll-host__hint">
      {result.registered_participants > 0
        ? 'Yanıt oranı, bu anket oturumuna kayıtlı katılımcılara göredir.' + (result.status === 'open' ? ' Anket açıkken geçicidir.' : '')
        : 'Henüz kayıtlı katılımcı yok; yanıt oranı hesaplanamaz.'}
    </p>
    <div className="qb-poll-host__bars">
      {result.options.map(item => <div key={item.index}>
        <div className="qb-poll-host__row"><span>{item.label}</span><strong>{item.votes} oy · {item.percent}%</strong></div>
        <div className="qb-poll-host__track" role="progressbar" aria-label={item.label}
          aria-valuemin="0" aria-valuemax="100" aria-valuenow={item.percent}>
          <div style={{ width: item.percent + '%' }} />
        </div>
      </div>)}
    </div>
  </>;
}
