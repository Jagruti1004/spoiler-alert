"use client";

import { AnimatePresence, motion } from "framer-motion";

/** Full-screen cinematic background: a slowly drifting wall of popular posters (decoration
 *  only, never the current answer), or the answer's poster on the result screen. */
export default function Backdrop({ posters, focusPoster }: { posters: string[]; focusPoster?: string | null }) {
  const wall = posters.length ? Array.from({ length: 90 }, (_, i) => posters[i % posters.length]) : [];
  return (
    <div aria-hidden className="fixed inset-0 z-0 overflow-hidden bg-bg">
      <AnimatePresence mode="wait">
        {focusPoster ? (
          <motion.div
            key={focusPoster}
            className="absolute inset-0"
            initial={{ opacity: 0, scale: 1.1 }}
            animate={{ opacity: 0.4, scale: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 1.2, ease: [0.2, 0.8, 0.2, 1] }}
          >
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={focusPoster} alt="" className="h-full w-full object-cover blur-2xl saturate-150" />
          </motion.div>
        ) : wall.length ? (
          <motion.div
            key="wall"
            className="absolute inset-0"
            initial={{ opacity: 0 }}
            animate={{ opacity: 0.38 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 1.5 }}
          >
            <div className="poster-drift grid w-[150%] -translate-x-[16%] -translate-y-[8%] grid-cols-7 gap-2 sm:grid-cols-12 sm:gap-3">
              {wall.map((src, i) => (
                // eslint-disable-next-line @next/next/no-img-element
                <img key={i} src={src} alt="" className="aspect-[2/3] w-full rounded-md object-cover grayscale-[35%]" />
              ))}
            </div>
          </motion.div>
        ) : null}
      </AnimatePresence>
      <div className="absolute inset-0 bg-gradient-to-b from-bg/35 via-bg/75 to-bg" />
      <div className="spotlight absolute inset-0" />
      <div className="vignette absolute inset-0" />
      <div className="grain" />
    </div>
  );
}
