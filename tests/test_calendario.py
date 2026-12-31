import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import calendario
from test_agendador import ha_tela


class TesteDatas(unittest.TestCase):
    def test_semanas_comecam_no_domingo_e_cobrem_o_mes(self):
        for ano, mes in ((2026, 2), (2026, 12), (2027, 1), (2028, 2)):
            dias = [d for s in calendario.semanas(ano, mes) for d in s]
            self.assertEqual((len(dias), dias[0].weekday()), (42, 6))
            self.assertTrue(dias[0] <= date(ano, mes, 1) <= dias[6])

    def test_somar_meses(self):
        self.assertEqual(calendario.somar_meses(date(2026, 12, 31), 1), date(2027, 1, 31))
        self.assertEqual(calendario.somar_meses(date(2027, 1, 31), 1), date(2027, 2, 28))
        self.assertEqual(calendario.somar_meses(date(2027, 1, 5), -1), date(2026, 12, 5))


@unittest.skipUnless(ha_tela(), "sem tela para o tkinter")
class TesteCampo(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        import tema
        self.raiz = tk.Tk()
        self.addCleanup(self.raiz.destroy)
        tema.aplicar(self.raiz)
        self.raiz.geometry("800x600+0+0")
        self.valor = tk.StringVar(self.raiz, "20/03/2027")
        self.minimo = date(2027, 3, 10)
        self.campo = calendario.CampoData(self.raiz, self.valor, lambda: self.minimo)
        self.campo.pack()
        self.raiz.update()

    def abrir(self):
        self.campo.botao.invoke()
        self.raiz.update()
        return self.campo.janela

    def test_escolhe_com_o_mouse(self):
        janela = self.abrir()
        self.assertEqual(janela.titulo.cget("text"), "Março de 2027")
        celula = janela.celulas[janela.dias.index(date(2027, 3, 25))]
        celula.event_generate("<ButtonRelease-1>")
        self.assertEqual(self.valor.get(), "25/03/2027")
        self.assertFalse(janela.winfo_exists())

    def test_dia_antes_do_minimo_nao_e_aceito(self):
        janela = self.abrir()
        janela.escolher(date(2027, 3, 9))
        self.assertEqual(self.valor.get(), "20/03/2027")
        janela.mudar_mes(-1)
        self.assertEqual(janela.cursor, self.minimo)

    def test_teclado(self):
        janela = self.abrir()
        for tecla in ("<Right>", "<Down>", "<Next>", "<Return>"):
            janela.event_generate(tecla)
        self.assertEqual(self.valor.get(), "28/04/2027")
        janela = self.abrir()
        janela.event_generate("<Escape>")
        self.assertFalse(janela.winfo_exists())
        self.assertEqual(self.valor.get(), "28/04/2027")

    def test_clique_fora_fecha_sem_mudar(self):
        janela = self.abrir()
        janela.event_generate("<Button-1>", x=-50, y=-5, rootx=1, rooty=590)
        self.assertFalse(janela.winfo_exists())
        self.assertEqual(self.valor.get(), "20/03/2027")

    def test_data_invalida_abre_no_minimo(self):
        self.valor.set("99/99")
        self.assertEqual(self.abrir().cursor, self.minimo)


@unittest.skipUnless(ha_tela(), "sem tela para o tkinter")
class TesteRolagem(unittest.TestCase):
    def test_barra_aparece_quando_o_conteudo_cresce(self):
        import time
        import tkinter as tk

        from youtube.widgets import Rolagem
        raiz = tk.Tk()
        self.addCleanup(raiz.destroy)
        raiz.geometry("400x200+0+0")
        pagina = Rolagem(raiz)
        pagina.pack(fill="both", expand=True)

        def esperar(visivel):
            fim = time.monotonic() + 3
            while bool(pagina.barra.winfo_manager()) != visivel and time.monotonic() < fim:
                raiz.update()
                time.sleep(0.02)
            self.assertEqual(bool(pagina.barra.winfo_manager()), visivel)

        for _ in range(20):
            raiz.update()
        esperar(False)
        alto = tk.Frame(pagina.corpo, height=500, width=10)
        alto.pack()
        esperar(True)
        alto.destroy()
        tk.Frame(pagina.corpo, height=20, width=10).pack()
        esperar(False)


@unittest.skipUnless(ha_tela(), "sem tela para o tkinter")
class TesteMinimoDaTela(unittest.TestCase):
    def test_final_nao_vem_antes_da_inicial(self):
        from types import SimpleNamespace

        from youtube.tela_programar import PaginaModelos
        futuro = date.today() + timedelta(days=9)
        for inicial, esperado in (("", date.today()), ("2020-01-01", date.today()),
                                  (futuro.isoformat(), futuro)):
            self.assertEqual(PaginaModelos._minimo_final(SimpleNamespace(data_inicial=inicial)),
                             esperado)


if __name__ == "__main__":
    unittest.main()
