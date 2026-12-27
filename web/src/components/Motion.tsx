import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from 'react';

/** Reactive media-query hook for OS "Reduce Motion" accessibility preference */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState<boolean>(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false;
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  });

  useEffect(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return;
    const mq = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onChange = (e: MediaQueryListEvent) => setReduced(e.matches);
    mq.addEventListener?.('change', onChange);
    return () => mq.removeEventListener?.('change', onChange);
  }, []);

  return reduced;
}

/**
 * Interruptible, tabular-num safe numeric ticker.
 * - Never counts up from zero on initial mount (starts at target).
 * - When `value` changes (e.g. track switch or simulated audit score), smoothly eases
 *   from the current mid-flight value so rapid repeated clicks stay completely fluid.
 * - Respects `prefers-reduced-motion: reduce`.
 */
export function AnimatedNumber({
  value,
  format,
  duration = 280,
  className,
}: {
  value: number;
  format: (n: number) => string;
  duration?: number;
  className?: string;
}) {
  const reduced = usePrefersReducedMotion();
  const [display, setDisplay] = useState<number>(value);
  const currentRef = useRef<number>(value);
  const rafRef = useRef<number | null>(null);
  const mountedRef = useRef<boolean>(false);

  useEffect(() => {
    if (!mountedRef.current) {
      mountedRef.current = true;
      currentRef.current = value;
      setDisplay(value);
      return;
    }

    if (reduced || !Number.isFinite(value) || !Number.isFinite(currentRef.current)) {
      currentRef.current = value;
      setDisplay(value);
      return;
    }

    const from = currentRef.current;
    const delta = value - from;
    if (Math.abs(delta) < 1e-6) {
      currentRef.current = value;
      setDisplay(value);
      return;
    }

    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    const start = performance.now();

    const step = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      // Fluid Apple ease-out cubic
      const eased = 1 - Math.pow(1 - t, 3);
      const next = from + delta * eased;
      currentRef.current = next;
      setDisplay(next);
      if (t < 1) {
        rafRef.current = requestAnimationFrame(step);
      } else {
        currentRef.current = value;
        setDisplay(value);
        rafRef.current = null;
      }
    };

    rafRef.current = requestAnimationFrame(step);
    return () => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, [value, duration, reduced]);

  return <span className={className}>{format(display)}</span>;
}

/**
 * Pure CSS Grid height-collapse disclosure (`0fr` <-> `1fr`).
 * Interruptible mid-flight, zero layout-measuring jank, hides focusable descendants when closed.
 */
export function Collapsible({
  open,
  children,
  className = '',
  id,
}: {
  open: boolean;
  children: ReactNode;
  className?: string;
  id?: string;
}) {
  return (
    <div
      id={id}
      className={`collapse-shell ${open ? 'is-open' : ''} ${className}`}
      aria-hidden={!open}
    >
      <div className="collapse-inner">{children}</div>
    </div>
  );
}

/**
 * Measures the active option inside a segmented control or tab bar and returns
 * GPU-accelerated translate3d + width styles for a gliding Apple-style indicator.
 * Suppresses transition on first paint so it never flies in from x=0 on mount.
 */
export function useSlidingIndicator(
  containerRef: RefObject<HTMLElement | null>,
  activeSelector: string,
  deps: readonly unknown[]
): { style: CSSProperties; ready: boolean; animated: boolean } {
  const [rect, setRect] = useState<{ left: number; width: number } | null>(null);
  const [animated, setAnimated] = useState(false);
  const hasPaintedRef = useRef(false);

  useLayoutEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const measure = () => {
      const target = container.querySelector<HTMLElement>(activeSelector);
      if (!target) {
        setRect(null);
        return;
      }
      const next = { left: target.offsetLeft, width: target.offsetWidth };
      setRect((prev) =>
        prev && prev.left === next.left && prev.width === next.width ? prev : next
      );
      if (!hasPaintedRef.current) {
        hasPaintedRef.current = true;
        requestAnimationFrame(() => setAnimated(true));
      }
    };

    measure();

    if (typeof ResizeObserver !== 'undefined') {
      const ro = new ResizeObserver(measure);
      ro.observe(container);
      const target = container.querySelector<HTMLElement>(activeSelector);
      if (target) ro.observe(target);
      return () => ro.disconnect();
    }
    window.addEventListener('resize', measure);
    return () => window.removeEventListener('resize', measure);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [containerRef, activeSelector, ...deps]);

  if (!rect) {
    return {
      style: { opacity: 0 },
      ready: false,
      animated: false,
    };
  }

  return {
    style: {
      transform: `translate3d(${rect.left}px, 0, 0)`,
      width: `${rect.width}px`,
      opacity: 1,
    },
    ready: true,
    animated,
  };
}
