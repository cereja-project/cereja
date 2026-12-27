"""Numbers in words, in both directions."""

from decimal import Decimal
import unittest

from cereja.mltools.preprocess import convert_number_to_spelled, convert_spelled_to_number


class SpelledNumbersCase(unittest.TestCase):
    def check(self, convert, examples):
        for text, expected in examples.items():
            with self.subTest(text=text):
                self.assertEqual(convert(text), expected)


class NumberToSpelledTest(SpelledNumbersCase):
    def check_spelled(self, examples):
        self.check(convert_number_to_spelled, examples)

    def test_whole_numbers(self):
        self.check_spelled({
            '0': 'zero',
            '14': 'catorze',
            '16 17 19': 'dezesseis dezessete dezenove',
            '21': 'vinte e um',
            '100 101 200': 'cem cento e um duzentos',
            '1000 1001 1100 1101': 'mil mil e um mil e cem mil cento e um',
            '2345 e 2.345': 'dois mil trezentos e quarenta e cinco e dois mil trezentos e quarenta e cinco',
            '1.200.000': 'um milhão e duzentos mil',
            '1.234.567': 'um milhão duzentos e trinta e quatro mil quinhentos e sessenta e sete',
            '2.000.000.000': 'dois bilhões',
            '-5 graus': 'menos cinco graus',
        })

    def test_number_too_long_goes_digit_by_digit(self):
        self.assertTrue(convert_number_to_spelled('9' * 15).startswith('novecentos e noventa e nove trilhões'))
        self.assertEqual(convert_number_to_spelled('1234567890123456'),
                         'um dois três quatro cinco seis sete oito nove zero um dois três quatro cinco seis')
        # Longer than what int() reads.
        self.assertEqual(convert_number_to_spelled('7' * 5000), ' '.join(['sete'] * 5000))

    def test_number_instead_of_text(self):
        self.check_spelled({
            2345: 'dois mil trezentos e quarenta e cinco',
            -7.5: 'menos sete vírgula cinco',
            0.1: 'zero vírgula um',
            Decimal('1000.05'): 'mil vírgula zero cinco',
        })
        with self.assertRaises(TypeError):
            convert_number_to_spelled(['1'])

    def test_decimals(self):
        self.check_spelled({
            '3,14': 'três vírgula catorze',
            '0,05': 'zero vírgula zero cinco',
            '1,375': 'um vírgula trezentos e setenta e cinco',
            '3,14159': 'três vírgula um quatro um cinco nove',
            'Python 3.13': 'Python três ponto treze',
            '1.2.3': 'um ponto dois ponto três',
        })

    def test_money(self):
        self.check_spelled({
            'Custa R$ 2.345,50.': 'Custa dois mil trezentos e quarenta e cinco reais e cinquenta centavos.',
            'R$ 1,00': 'um real',
            'R$1,01': 'um real e um centavo',
            'R$ 0,50': 'cinquenta centavos',
            'R$ 10,5': 'dez reais e cinquenta centavos',
            'R$ 5,899': 'cinco vírgula oitocentos e noventa e nove reais',
            'R$ 1.000.000': 'um milhão de reais',
            'R$ 2,5 milhões': 'dois vírgula cinco milhões de reais',
            'R$ 3 mil': 'três mil reais',
            '-R$ 5': 'menos cinco reais',
            'US$ 20 ou € 5': 'vinte dólares ou cinco euros',
        })

    def test_percentages(self):
        self.check_spelled({
            '19%': 'dezenove por cento',
            '7,5 %': 'sete vírgula cinco por cento',
            '10-20%': 'dez a vinte por cento',
            '2% das pessoas': 'dois por cento das pessoas',
        })

    def test_times(self):
        self.check_spelled({
            'às 14h30': 'às catorze horas e trinta',
            'às 14:30': 'às catorze horas e trinta',
            '1h, 2h e 21h': 'uma hora, duas horas e vinte e uma horas',
            '0h30': 'zero hora e trinta',
            '1h30min': 'uma hora e trinta',
            'às 2 da tarde': 'às duas da tarde',
            '2 horas': 'duas horas',
        })

    def test_dates(self):
        self.check_spelled({
            '25/12/2026': 'vinte e cinco de dezembro de dois mil e vinte e seis',
            '01/05/98': 'primeiro de maio de mil novecentos e noventa e oito',
            '2026-12-27': 'vinte e sete de dezembro de dois mil e vinte e seis',
            'dia 5/1': 'dia cinco de janeiro',
            'em 25/12': 'em vinte e cinco de dezembro',
            'em 29/02': 'em vinte e nove de fevereiro',
        })
        self.assertNotIn('fevereiro', convert_number_to_spelled('31/02/2026'))

    def test_gender_of_what_is_counted(self):
        self.check_spelled({
            '1 pessoa e 2 dias': 'uma pessoa e dois dias',
            '200 páginas': 'duzentas páginas',
            '2 mil pessoas': 'duas mil pessoas',
            '2 milhões de pessoas': 'dois milhões de pessoas',
            '2.000.000 pessoas': 'dois milhões de pessoas',
            '2 mensagens, 2 vezes e 2 opções': 'duas mensagens, duas vezes e duas opções',
            '2 mulheres e 2 mãos': 'duas mulheres e duas mãos',
            '2 problemas, 200 gramas e 2 corações': 'dois problemas, duzentos gramas e dois corações',
            '101 dálmatas e 2 canais': 'cento e um dálmatas e dois canais',
            '1 ou 2 pessoas': 'uma ou duas pessoas',
            '2-3 semanas': 'duas a três semanas',
        })

    def test_number_that_counts_nothing_stays_masculine(self):
        self.check_spelled({
            'de 1 a 10': 'de um a dez',
            'de 2 para 3': 'de dois para três',
            'o capítulo 2 começa': 'o capítulo dois começa',
            'o item 1 trata': 'o item um trata',
        })

    def test_ordinals_and_degrees(self):
        self.check_spelled({
            '1º lugar e 2ª vez': 'primeiro lugar e segunda vez',
            '115º': 'centésimo décimo quinto',
            '25ºC, 1 °C e 36,5°C': 'vinte e cinco graus Celsius, um grau Celsius e trinta e seis vírgula cinco graus Celsius',
        })

    def test_ranges_fractions_and_proportions(self):
        self.check_spelled({
            '2020-2024': 'dois mil e vinte a dois mil e vinte e quatro',
            '1/2 xícara e 1/2 litro': 'meia xícara e meio litro',
            '3/4': 'três quartos',
            '10/10': 'dez barra dez',
            '1920x1080 em 16:9': 'mil novecentos e vinte por mil e oitenta em dezesseis por nove',
            '10x mais': 'dez vezes mais',
        })

    def test_codes(self):
        self.check_spelled({
            '98765-4321': 'nove oito sete seis cinco, quatro três dois um',
            '01310-100': 'zero um três um zero, um zero zero',
            '123.456.789-09': 'um dois três, quatro cinco seis, sete oito nove, zero nove',
            '007': 'zero zero sete',
        })

    def test_numbers_inside_words_and_brackets(self):
        self.check_spelled({
            'MP3, H2O e E4B': 'MP3, H2O e E4B',
            'covid-19 e 10km': 'covid-dezenove e dez km',
            '[laughter] [B EY1 S] [pausa 2] 5': '[laughter] [B EY1 S] [pausa 2] cinco',
        })

    def test_text_without_numbers_is_not_changed(self):
        for text in ('', 'Olá,  mundo!\n', '- um, dois e três'):
            self.assertEqual(convert_number_to_spelled(text), text)

    def test_unsupported_language(self):
        with self.assertRaises(ValueError):
            convert_number_to_spelled('1', lang='en')


class SpelledToNumberTest(SpelledNumbersCase):
    def test_scales_multiply_what_comes_before(self):
        self.check(convert_spelled_to_number, {
            'dois mil trezentos e quarenta e cinco': '2345',
            'mil e cem': '1100',
            'duzentos mil': '200000',
            'dois milhões trezentos mil e um': '2300001',
            'um trilhão e dois bilhões': '1002000000000',
            'tenho dois mil trezentos e um livros': 'tenho 2301 livros',
            'duas mil e vinte e uma pessoas': '2021 pessoas',
        })

    def test_scales_multiply_in_english(self):
        self.assertEqual(convert_spelled_to_number('two hundred thirty-one', lang='en'), '231')
        self.assertEqual(
            convert_spelled_to_number('two million three hundred thousand one hundred five', lang='en'), '2300105')

    def test_words_that_did_not_change(self):
        self.check(convert_spelled_to_number, {
            'cento e vinte e três': '123',
            'quatorze': '14',
            'uma casa': 'uma casa',
            'nenhum número aqui': 'nenhum número aqui',
        })

    def test_unsupported_language(self):
        with self.assertRaises(ValueError):
            convert_spelled_to_number('uno', lang='es')

    def test_reads_what_the_other_function_writes(self):
        numbers = [*range(1, 2200), 10 ** 15 - 1, *(10 ** power + 7 ** power for power in range(4, 15))]
        for number in numbers:
            with self.subTest(number=number):
                self.assertEqual(convert_spelled_to_number(convert_number_to_spelled(number)), str(number))


if __name__ == '__main__':
    unittest.main()
