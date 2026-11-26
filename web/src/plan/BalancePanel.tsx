// Панель «Контроль балансов» (спека §3.2): ΔЗаказы · ΔВыпуск · расхождение по
// месяцам окна; градуировка Q3 (≥2 % красный / ≥0,5 % янтарный / нейтральный),
// сигнал дублирован текстом; первый месяц окна — «—» (Q5). Подпись про снимок
// сверки (запись — окно 025).

import { balSignal, fmt } from "./formulas";
import { monthMeta } from "./months";
import type { Vitrine } from "./formulas";
import { cellCls } from "./Cells";

export function BalancePanel({ vitrine }: { vitrine: Vitrine }) {
  return (
    <section className="fp-bal">
      <div className="fp-bal-h">
        <h2>Контроль балансов</h2>
        <span
          className="sub"
          data-tip="Δ месяц-к-месяцу; расхождение ΔЗаказы − ΔВыпуск ожидаемо (ФД §4). Балансы — золото-группы (В4), как ИТОГО"
        >
          ΔЗаказы · ΔВыпуск · расхождение
        </span>
        <span
          className="sub"
          data-tip="Служебный снимок сверки пишется при записи версии плана (окно 025); запись входов (024) его не пишет"
        >
          снимок сверки — при записи версии плана (025)
        </span>
      </div>
      <table className="fp-balt">
        <thead>
          <tr>
            <th style={{ textAlign: "left" }}>Месяц</th>
            <th>Баланс «Заказы»</th>
            <th>Баланс «Выпуск»</th>
            <th>Δ Заказы</th>
            <th>Δ Выпуск</th>
            <th>Расхождение</th>
            <th style={{ textAlign: "left" }}>Сигнал</th>
          </tr>
        </thead>
        <tbody>
          {vitrine.bal.map((b) => {
            const s = balSignal(b);
            return (
              <tr key={b.month}>
                <td className="l">{monthMeta(b.month).label}</td>
                <td>{fmt(b.b1)}</td>
                <td>{fmt(b.b2)}</td>
                <td>{fmt(b.d1)}</td>
                <td>{fmt(b.d2)}</td>
                <td
                  className={cellCls(b.div == null ? "nullv" : undefined)}
                  style={{ fontWeight: 700, color: s.cls === "red" ? "var(--fp-danger)" : s.cls === "amb" ? "var(--fp-warn)" : "var(--fp-ink)" }}
                >
                  {fmt(b.div)}
                </td>
                <td>
                  <span className={`fp-sig ${s.cls}`}>{s.label}</span>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}
