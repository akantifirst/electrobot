"""Tests for the quick calculation and the reverse calculation.

Run from the bot folder:  python -m unittest discover -s tests -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import calc  # noqa: E402
import reverse  # noqa: E402
from common import load_provided, laying_provided  # noqa: E402

# Inputs of the quick calculation used in the README / help texts
QUICK_INPUTS = ['23kw', '45a', '12kw 1% nycwy', 'UV-AV-01 12a 0,8', '12kw e1 30m', 'UV-AV-EG 23kw 56m',
                '10a 230v', '250a e1 80m', '40a 0.85 0.5g', '15kw hager', '15kw siemens']


def quick(text):
    return calc.format_values(calc.calc(calc.parse_input(text)))


class ParseInputTest(unittest.TestCase):
    def test_trailing_and_double_blanks(self):
        self.assertEqual(calc.parse_input('23kw '), calc.parse_input('23kw'))
        self.assertEqual(calc.parse_input('  23kw   30m '), calc.parse_input('23kw 30m'))

    def test_empty_input(self):
        self.assertIsNone(calc.parse_input('   '))

    def test_parameter_is_not_a_name(self):
        parsed = calc.parse_input('nycwy 12kw')
        self.assertEqual(parsed[0], 'uv-av-xx')
        self.assertEqual(parsed[6], 'nycwy')
        self.assertEqual(calc.parse_input('abb 10a')[10], 'abb')

    def test_name(self):
        self.assertEqual(calc.parse_input('UV-AV-01 12a 0,8')[0], 'uv-av-01')

    def test_no_text(self):
        self.assertIsNone(load_provided(None))
        self.assertIsNone(laying_provided(None))


class QuickCalculationTest(unittest.TestCase):
    def test_examples_work(self):
        for text in QUICK_INPUTS:
            with self.subTest(text=text):
                result = quick(text)
                self.assertNotIn('?', result['section'])

    def test_63a_is_three_pole_mcb(self):
        result = quick('63a')
        self.assertEqual(result['cb_type'], 'S203-B63')
        self.assertEqual(result['release'], '-')

    def test_current_above_largest_breaker(self):
        result = quick('5000kw')
        self.assertEqual(result['cb_type'], '?')

    def test_voltage_drop_limit_respected(self):
        for text in ['500kw 300m', '30kw 150m', '20a 230v 400m', '16a 230v 30m', '100kw f2 50m']:
            with self.subTest(text=text):
                computed = calc.calc(calc.parse_input(text))
                du, du_max = computed[13], calc.parse_input(text)[11]
                self.assertLessEqual(du, du_max)

    def test_mcb_rating_not_above_ampacity(self):
        """Ib <= In <= Iz for all miniature circuit breakers"""
        for laying in ['a1', 'b2', 'c1', 'e1', 'd1']:
            for voltage in ['230v', '400v']:
                for current in range(1, 64):
                    text = f'{current}a {laying} {voltage} 1m'
                    computed = calc.calc(calc.parse_input(text))
                    section, system = computed[11], computed[12]
                    rating = calc.breaker_rating(current, 'abb')
                    iz = dict(calc.ampacity_table(laying, computed[3]))[section] * system
                    with self.subTest(text=text):
                        self.assertLessEqual(rating, iz)

    def test_single_phase_voltage_drop(self):
        # dU = 2 * I * L * (ro * cos / S + X * sin / 1000) / U
        du = calc.voltage_drop(230, 30, 16, 1.0, 'cu', 2.5)
        self.assertAlmostEqual(du, 100 * 2 * 16 * 30 * 0.0225 / 2.5 / 230, places=6)

    def test_siemens_8a(self):
        self.assertEqual(quick('8a siemens')['cb_type'], '5SL6 308-6')


class SectionDetectionTest(unittest.TestCase):
    def test_sections(self):
        for text in ['5x16mm2', '16mm²', '16 mm2', '3x2,5', '5 x 16', '2x5x240 f2', '16qmm e1 30m', '5×10']:
            with self.subTest(text=text):
                self.assertTrue(reverse.section_provided(text))

    def test_quick_inputs_are_not_sections(self):
        for text in QUICK_INPUTS + ['30m', '0,95', '1%', 'uv-2x 10a', '/hv', 'Fertig', None, '']:
            with self.subTest(text=text):
                self.assertFalse(reverse.section_provided(text))

    def test_parse(self):
        data = reverse.parse_reverse('2x5x240 f2 abb 1%')
        self.assertEqual((data['systems'], data['cores'], data['section']), (2, 5, 240.0))
        self.assertEqual((data['laying'], data['du_max'], data['voltage']), ('f2', 1.0, 400))
        self.assertIsNone(data['length'])
        self.assertIsNone(data['current'])

    def test_three_cores_is_single_phase(self):
        self.assertEqual(reverse.parse_reverse('3x2,5')['voltage'], 230)
        self.assertEqual(reverse.parse_reverse('3x2,5 400v')['voltage'], 400)
        self.assertEqual(reverse.parse_reverse('5x2,5')['voltage'], 400)
        self.assertEqual(reverse.parse_reverse('16mm2')['voltage'], 400)

    def test_load_and_length(self):
        data = reverse.parse_reverse('5x10 20a 45m')
        self.assertEqual(data['current'], 20)
        self.assertEqual(data['length'], 45)


class ReverseCalculationTest(unittest.TestCase):
    def test_single_phase_mcb(self):
        data = reverse.parse_reverse('3x2,5 b2')
        result = reverse.reverse_calc(data)
        self.assertEqual(result['iz'], 23.0)           # B2, 2 loaded conductors
        self.assertEqual(result['rating'], 20.0)
        self.assertEqual(result['cb_type'], 'S201-B20')
        self.assertTrue(result['mcb'])
        self.assertAlmostEqual(result['l_off'], 0.95 * 230 / (5 * 20 * 2 * 0.0225 / 2.5), places=6)
        self.assertAlmostEqual(result['l_max'], min(result['l_du'], result['l_off']), places=6)

    def test_load_selects_breaker(self):
        result = reverse.reverse_calc(reverse.parse_reverse('5x10 e1 20a'))
        self.assertEqual(result['rating'], 20.0)       # smallest In >= Ib
        self.assertEqual(result['rating_max'], 50.0)   # largest In <= Iz = 60 A
        self.assertTrue(result['load_ok'])

    def test_mccb_adjustable(self):
        # 5x25 E1.3: Iz = 101 A -> largest In <= Iz is 100 A, Ir can be set up to Iz
        result = reverse.reverse_calc(reverse.parse_reverse('5x25 e1 90a'))
        self.assertTrue(result['load_ok'])
        self.assertEqual(result['i_max'], 101.0)

    def test_three_phase_mccb(self):
        result = reverse.reverse_calc(reverse.parse_reverse('5x16mm2 e1'))
        self.assertEqual(result['iz'], 80.0)
        self.assertEqual(result['rating'], 80.0)
        self.assertEqual(result['i_max'], 80.0)
        self.assertFalse(result['mcb'])
        self.assertIsNone(result['l_off'])

    def test_parallel_systems(self):
        single = reverse.reverse_calc(reverse.parse_reverse('5x240 f2'))
        double = reverse.reverse_calc(reverse.parse_reverse('2x5x240 f2'))
        self.assertEqual(double['iz'], 2 * single['iz'])

    def test_max_length_gives_du_max(self):
        data = reverse.parse_reverse('5x10 20a')
        result = reverse.reverse_calc(data)
        du = calc.voltage_drop(400, result['l_du'], 20, data['phi'], 'cu', 10)
        self.assertAlmostEqual(du, data['du_max'], places=6)

    def test_overload(self):
        result = reverse.reverse_calc(reverse.parse_reverse('5x1,5 e1 30a'))
        self.assertFalse(result['load_ok'])

    def test_round_trip_with_quick_calculation(self):
        """The section of the quick calculation must carry its load and length in the reverse calculation"""
        for text in ['23kw 30m', '45a 20m', '16a 230v 30m', '12kw e1 30m', '30kw 150m']:
            computed = calc.calc(calc.parse_input(text))
            section, system, length = computed[11], computed[12], computed[7]
            voltage, laying = computed[3], computed[5]
            cores = 5 if voltage > 240 else 3
            prefix = f'{system}x' if system > 1 else ''
            data = reverse.parse_reverse(f'{prefix}{cores}x{calc.format_number(section)} {laying} '
                                         f'{voltage:.0f}v {computed[2]}a')
            result = reverse.reverse_calc(data)
            with self.subTest(text=text):
                self.assertTrue(result['load_ok'])
                self.assertGreaterEqual(result['l_du'] + 1e-6, length)

    def test_answer_without_load(self):
        data = reverse.parse_reverse('5x16mm2 e1')
        text = reverse.format_reverse(data, reverse.reverse_calc(data))
        for part in ['Iz=80,0A', 'XT1N 100', 'TMD80A', 'In=80A, Ir ≤ 80,0A', 'Leistung max:   P=52,7kW']:
            self.assertIn(part, text)
        self.assertNotIn('Schutz max', text)

    def test_unknown_section(self):
        with self.assertRaises(ValueError):
            reverse.reverse_calc(reverse.parse_reverse('5x7mm2'))
        with self.assertRaises(ValueError):
            reverse.reverse_calc(reverse.parse_reverse('5x1,5 f2'))   # F2 only from 25 mm²

    def test_answer_text(self):
        data = reverse.parse_reverse('3x2,5 b2 25m 10a')
        text = reverse.format_reverse(data, reverse.reverse_calc(data))
        for part in ['Iz=23,0A', 'S201-B10', 'In=10A', 'Schutz max:     In=20A (S201-B20)', 'L max:',
                     'bei L=25m', 'Überlastschutz erfüllt', 'überschreitet 1,5%']:
            self.assertIn(part, text)


if __name__ == '__main__':
    unittest.main()
