import { useId } from 'react';
import { motion, useReducedMotion } from 'framer-motion';

export type PipMood = 'happy' | 'alert' | 'guiding' | 'thinking' | 'celebrating';

interface PipMascotProps {
  mood?: PipMood;
  size?: number;
  label?: string;
}

/**
 * PIP — The MEDGUARD Supply Resilience Guardian.
 * Friendly studio-3D shaded capsule mascot in sage green, soft teal, and ivory.
 */
export function PipMascot({ mood = 'happy', size = 104, label = 'PIP, MEDGUARD assistant' }: PipMascotProps) {
  const uid = useId().replace(/:/g, '');
  const reducedMotion = useReducedMotion();

  const bodyGrad = `pipBody-${uid}`;
  const domeGrad = `pipDome-${uid}`;
  const coatGrad = `pipCoat-${uid}`;
  const shadowGrad = `pipShadow-${uid}`;

  const accentColor =
    mood === 'alert'
      ? '#C86D51'
      : mood === 'celebrating'
        ? '#4C6B4E'
        : mood === 'thinking'
          ? '#76A6A0'
          : '#829C83';

  return (
    <motion.div
      initial={reducedMotion ? false : { opacity: 0, scale: 0.94 }}
      animate={{ opacity: 1, scale: 1 }}
      transition={{ duration: reducedMotion ? 0 : 0.3 }}
      className={reducedMotion ? '' : 'pip-float'}
      style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}
    >
      <svg
        width={size}
        height={size}
        viewBox="0 0 180 180"
        fill="none"
        role="img"
        aria-label={label}
      >
        <defs>
          <radialGradient id={domeGrad} cx="38%" cy="28%" r="65%">
            <stop offset="0%" stopColor="#FFFFFF" />
            <stop offset="55%" stopColor="#E6F0EC" />
            <stop offset="100%" stopColor="#BFD5CE" />
          </radialGradient>
          <radialGradient id={bodyGrad} cx="35%" cy="30%" r="70%">
            <stop offset="0%" stopColor="#A9C7C1" />
            <stop offset="55%" stopColor="#76A6A0" />
            <stop offset="100%" stopColor="#527D78" />
          </radialGradient>
          <linearGradient id={coatGrad} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#FFFFFF" />
            <stop offset="100%" stopColor="#EDE7DC" />
          </linearGradient>
          <radialGradient id={shadowGrad} cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="rgba(52,59,53,0.22)" />
            <stop offset="100%" stopColor="rgba(52,59,53,0)" />
          </radialGradient>
        </defs>

        {/* Ground soft shadow */}
        <ellipse cx="90" cy="164" rx="52" ry="9" fill={`url(#${shadowGrad})`} />

        {/* Small sage boots */}
        <rect x="61" y="144" width="22" height="14" rx="7" fill="#343B35" />
        <rect x="97" y="144" width="22" height="14" rx="7" fill="#343B35" />

        {/* Capsule main body (lower sage/teal + upper soft pearl dome) */}
        <rect x="38" y="24" width="104" height="126" rx="52" fill={`url(#${bodyGrad})`} />
        <path
          d="M38 76 C38 47 61 24 90 24 C119 24 142 47 142 76 L142 88 L38 88 Z"
          fill={`url(#${domeGrad})`}
        />
        {/* Specular capsule highlight */}
        <ellipse cx="66" cy="46" rx="14" ry="7" transform="rotate(-24 66 46)" fill="rgba(255,255,255,0.72)" />

        {/* Left & Right rounded arms */}
        <ellipse cx="32" cy="112" rx="11" ry="15" transform="rotate(14 32 112)" fill="#76A6A0" />
        <ellipse cx="148" cy="108" rx="11" ry="15" transform="rotate(-18 148 108)" fill="#76A6A0" />

        {/* Mini capsule held when guiding or celebrating */}
        {(mood === 'guiding' || mood === 'celebrating') && (
          <g transform="translate(144, 74) rotate(12)">
            <rect x="0" y="0" width="12" height="22" rx="6" fill="#FFFFFF" stroke="#343B35" strokeWidth="1.4" />
            <path d="M0 11 L12 11 L12 16 C12 19.3 9.3 22 6 22 C2.7 22 0 19.3 0 16 Z" fill={accentColor} />
          </g>
        )}

        {/* Crisp Ivory Coat Jacket */}
        <path
          d="M37 98 C37 91 44 87 52 87 L128 87 C136 87 143 91 143 98 L143 136 C143 144 136 149 128 149 L52 149 C44 149 37 144 37 136 Z"
          fill={`url(#${coatGrad})`}
          stroke="rgba(52,59,53,0.14)"
          strokeWidth="1.5"
        />
        {/* Coat center seam + lapels */}
        <line x1="90" y1="98" x2="90" y2="149" stroke="rgba(52,59,53,0.16)" strokeWidth="1.5" />
        <path d="M72 87 L90 105 L108 87" fill="#E3ECE7" stroke="rgba(52,59,53,0.12)" strokeWidth="1.2" />

        {/* Tiny Shield Emblem on pocket */}
        <g transform="translate(103, 114)">
          <path
            d="M11 0 L22 4 V11 C22 17 17.5 21.5 11 24 C4.5 21.5 0 17 0 11 V4 Z"
            fill={accentColor}
          />
          <path d="M11 6 V17 M6.5 11.5 H15.5" stroke="#FFFFFF" strokeWidth="2.4" strokeLinecap="round" />
        </g>

        {/* Draped Stethoscope */}
        <path
          d="M52 86 C52 108 66 119 72 126"
          stroke="#343B35"
          strokeWidth="3.2"
          strokeLinecap="round"
          fill="none"
        />
        <circle cx="72" cy="128" r="6.5" fill="#D4DDD9" stroke="#343B35" strokeWidth="2" />
        <circle cx="72" cy="128" r="2.6" fill="#76A6A0" />

        <path
          d="M128 86 C128 106 118 113 118 122"
          stroke="#343B35"
          strokeWidth="3"
          strokeLinecap="round"
          fill="none"
        />
        <path d="M112 122 C112 132 124 132 124 122" stroke="#343B35" strokeWidth="2.4" strokeLinecap="round" fill="none" />

        {/* Expressive Eyes & Cheeks */}
        <ellipse cx="66" cy="70" rx="6.5" ry="4" fill="rgba(226, 138, 128, 0.42)" />
        <ellipse cx="114" cy="70" rx="6.5" ry="4" fill="rgba(226, 138, 128, 0.42)" />

        {mood === 'celebrating' ? (
          <>
            <path d="M67 60 Q73 53 79 60" stroke="#343B35" strokeWidth="3.2" strokeLinecap="round" fill="none" />
            <path d="M101 60 Q107 53 113 60" stroke="#343B35" strokeWidth="3.2" strokeLinecap="round" fill="none" />
          </>
        ) : (
          <g className={reducedMotion ? '' : 'pip-eye'}>
            <circle cx="73" cy="59" r="6.4" fill="#2A302B" />
            <circle cx="71" cy="56.8" r="2.2" fill="#FFFFFF" />
            <circle cx="107" cy="59" r="6.4" fill="#2A302B" />
            <circle cx="105" cy="56.8" r="2.2" fill="#FFFFFF" />
          </g>
        )}

        {/* Brows */}
        {mood === 'alert' ? (
          <>
            <path d="M66 47 L78 49" stroke="#343B35" strokeWidth="2.4" strokeLinecap="round" />
            <path d="M114 47 L102 49" stroke="#343B35" strokeWidth="2.4" strokeLinecap="round" />
          </>
        ) : mood === 'thinking' ? (
          <>
            <path d="M66 48 Q73 45 79 48" stroke="#343B35" strokeWidth="2.2" strokeLinecap="round" fill="none" />
            <path d="M101 46 Q107 43 113 46" stroke="#343B35" strokeWidth="2.2" strokeLinecap="round" fill="none" />
          </>
        ) : (
          <>
            <path d="M67 48 Q73 45 78 48" stroke="#343B35" strokeWidth="2.2" strokeLinecap="round" fill="none" />
            <path d="M102 48 Q107 45 113 48" stroke="#343B35" strokeWidth="2.2" strokeLinecap="round" fill="none" />
          </>
        )}

        {/* Mouth */}
        {mood === 'alert' ? (
          <circle cx="90" cy="69" r="3.4" fill="#343B35" />
        ) : mood === 'thinking' ? (
          <path d="M84 68 Q90 66 96 68" stroke="#343B35" strokeWidth="2.6" strokeLinecap="round" fill="none" />
        ) : (
          <path d="M83 66 Q90 73 97 66" stroke="#343B35" strokeWidth="2.8" strokeLinecap="round" fill="none" />
        )}

        {/* Subtle sparkle when celebrating */}
        {mood === 'celebrating' && (
          <path d="M26 42 L29 34 L32 42 L40 45 L32 48 L29 56 L26 48 L18 45 Z" fill="#829C83" />
        )}
      </svg>
    </motion.div>
  );
}
