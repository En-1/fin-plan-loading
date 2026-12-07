// JS-тултип витрины (спека §7 JTooltip): содержимое с действием — [Откатить]
// черновика, строки «Изм от "дата"» стр. 2. Показ: mouseover / focus-visible
// (клавиатура), тач — long-press 500 мс (WCAG 2.1 AA, чек-лист I.15); Esc —
// закрыть (1.4.13 прерываемость); пока указатель на тултипе — не гаснет
// (1.4.13 наводимость). Портал в body: fixed-позиция над якорем, репозиция на
// scroll/resize (виртуализованные строки двигают якорь).

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactElement,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";

/** Пропсы, раскладываемые на элемент-якорь тултипа. */
export interface JsTipAnchorProps {
  ref: (el: HTMLElement | null) => void;
  onMouseEnter: () => void;
  onMouseLeave: () => void;
  onFocus: () => void;
  onBlur: () => void;
  onTouchStart: () => void;
  onTouchEnd: () => void;
  onTouchMove: () => void;
  onTouchCancel: () => void;
}

const CLOSE_DELAY = 200; // мост «якорь → тултип»: успеть довести указатель

export function useJsTip(render: () => ReactNode): {
  anchorProps: JsTipAnchorProps;
  tip: ReactNode;
} {
  const [open, setOpen] = useState(false);
  const anchorRef = useRef<HTMLElement | null>(null);
  const tipRef = useRef<HTMLDivElement | null>(null);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pressTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const cancelClose = () => {
    if (closeTimer.current != null) {
      clearTimeout(closeTimer.current);
      closeTimer.current = null;
    }
  };
  const scheduleClose = () => {
    cancelClose();
    closeTimer.current = setTimeout(() => setOpen(false), CLOSE_DELAY);
  };
  const openNow = () => {
    cancelClose();
    setOpen(true);
  };

  // закрытие: уход указателя с тултипа — сразу; Esc — прерываемость (1.4.13)
  const onTipEnter = useCallback(openNow, []);
  const onTipLeave = useCallback(() => {
    cancelClose();
    setOpen(false);
  }, []);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    // тач/клик мимо якоря и тултипа — закрыть (long-press не «прилипает»)
    const onDown = (e: PointerEvent | TouchEvent) => {
      const target = e.target as Node | null;
      if (
        target &&
        !tipRef.current?.contains(target) &&
        !anchorRef.current?.contains(target)
      ) {
        setOpen(false);
      }
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onDown, true);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onDown, true);
    };
  }, [open]);

  // позиция над якорем (fixed), обновление на scroll/resize; 030/П.6 —
  // не влезает над якорем (верх у среза вьюпорта) → перенос ПОД якорь:
  // обрезанный сверху поповер («видна только нижняя часть») не показывается
  const [pos, setPos] = useState<{ top: number; left: number; below: boolean } | null>(null);
  const place = useCallback(() => {
    const el = anchorRef.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const h = tipRef.current?.offsetHeight ?? 0; // 0 — тултип ещё не отрисован
    const below = h > 0 && r.top - 10 - h < 8;
    setPos({
      top: below ? r.bottom + 10 : Math.max(r.top - 10, 56),
      left: Math.max(12, Math.min(r.left + r.width / 2, window.innerWidth - 12)),
      below,
    });
  }, []);
  useEffect(() => {
    if (!open) return;
    place();
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("scroll", place, true);
      window.removeEventListener("resize", place);
    };
  }, [open, place]);
  // 030/П.6: первый place() не знает высоту тултипа — после монтирования
  // переприкинуть укладку, если над якорем не влезает
  useEffect(() => {
    if (!open || pos == null || pos.below) return;
    const t = tipRef.current;
    const el = anchorRef.current;
    if (t && el && t.offsetHeight > el.getBoundingClientRect().top - 18) place();
  }, [open, pos, place]);

  const setAnchor = useCallback((el: HTMLElement | null) => {
    anchorRef.current = el;
  }, []);

  const anchorProps: JsTipAnchorProps = {
    ref: setAnchor,
    onMouseEnter: openNow,
    onMouseLeave: scheduleClose,
    onFocus: openNow,
    onBlur: scheduleClose,
    onTouchStart: () => {
      // long-press (500 мс) — тач-эквивалент hover; прокрутка/отпуск — отмена
      if (pressTimer.current != null) return;
      pressTimer.current = setTimeout(() => {
        pressTimer.current = null;
        openNow();
      }, 500);
    },
    onTouchEnd: () => {
      if (pressTimer.current != null) {
        clearTimeout(pressTimer.current);
        pressTimer.current = null;
      }
    },
    onTouchMove: () => {
      if (pressTimer.current != null) {
        clearTimeout(pressTimer.current);
        pressTimer.current = null;
      }
    },
    onTouchCancel: () => {
      if (pressTimer.current != null) {
        clearTimeout(pressTimer.current);
        pressTimer.current = null;
      }
    },
  };

  const tip =
    open && pos != null
      ? createPortal(
          <div
            className={pos.below ? "fp-jtip below" : "fp-jtip"}
            role="tooltip"
            ref={tipRef}
            style={{ top: pos.top, left: pos.left }}
            onMouseEnter={onTipEnter}
            onMouseLeave={onTipLeave}
          >
            {render()}
          </div>,
          document.body,
        )
      : null;

  return { anchorProps, tip };
}

/** Обёртка: якорь рисует вызывающий (render-props — сетка таблицы не ломается). */
export function JsTip({
  content,
  children,
}: {
  content: ReactNode;
  children: (props: JsTipAnchorProps) => ReactElement;
}) {
  const { anchorProps, tip } = useJsTip(() => content);
  return (
    <>
      {children(anchorProps)}
      {tip}
    </>
  );
}
