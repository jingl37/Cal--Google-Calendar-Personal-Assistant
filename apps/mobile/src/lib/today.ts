import { useEffect, useState } from 'react';

/** Today, kept right when the day changes while the app is open. */
export function useToday(): Date {
  const [today, setToday] = useState(() => new Date());
  useEffect(() => {
    // Checked now and then instead of timed to midnight: timers stop while a phone or laptop sleeps.
    const id = setInterval(() => setToday((was) => {
      const now = new Date();
      return now.toDateString() === was.toDateString() ? was : now;
    }), 5000);
    return () => clearInterval(id);
  }, []);
  return today;
}
