import { StyleSheet, Text, View } from 'react-native';

import { Tap } from '@/components/ui';
import { addDays, formatDay, isoDate, startOfWeek } from '@/lib/time';
import { useSwipe } from '@/lib/use-swipe';
import { palette, type } from '@/lib/theme';

/** Seven day pills; swipe sideways for the next or previous week. */
export function WeekStrip({ selected, onSelect, busy }: { selected: Date; onSelect: (day: Date) => void; busy?: Set<string> }) {
  const start = startOfWeek(selected);
  const days = Array.from({ length: 7 }, (_, i) => addDays(start, i));
  const today = isoDate(new Date());
  const swipe = useSwipe((direction) => onSelect(addDays(selected, direction * 7)));

  return (
    <View {...swipe} style={styles.row} accessibilityHint="Swipe left or right to change the week">
      {days.map((day) => {
        const key = isoDate(day);
        const on = key === isoDate(selected);
        const isToday = key === today;
        return (
          <Tap key={key} label={formatDay(day)} selected={on} onPress={() => onSelect(day)}
            style={[styles.day, on && { backgroundColor: palette.text }, !on && isToday && styles.today]}>
            <Text style={[type.caption, { color: on ? palette.white : palette.textMuted }]}>{day.toLocaleDateString([], { weekday: 'short' })}</Text>
            <Text style={[type.heading, { color: on ? palette.white : palette.text }]}>{day.getDate()}</Text>
            <View style={[styles.dot, { backgroundColor: busy?.has(key) ? (on ? palette.lime : palette.limeDeep) : 'transparent' }]} />
          </Tap>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', gap: 2 },
  day: { flex: 1, height: 72, borderRadius: 22, alignItems: 'center', justifyContent: 'center', gap: 1 },
  today: { borderWidth: 2, borderColor: palette.text },
  dot: { width: 5, height: 5, borderRadius: 3 },
});
