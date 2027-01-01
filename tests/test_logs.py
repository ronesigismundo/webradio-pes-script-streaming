"""Leitura do log e aba Logs."""
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import registro
import tela_logs

LOG = """2027-01-01 15:00:09,348 INFO YouTube no ar
2027-01-01 15:10:21,394 WARNING ffmpeg Facebook: Error muxing a packet
2027-01-01 15:20:00,000 ERROR Falha ao atualizar a tela
Traceback (most recent call last):
ValueError: ação
"""


class TesteLeitura(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.arquivo = Path(pasta.name) / "agendador.log"

    def test_entradas_e_detalhes_do_erro(self):
        entradas = registro.interpretar("resto de linha\n" + LOG)
        self.assertEqual([e.nivel for e in entradas], ["INFO", "WARNING", "ERROR"])
        self.assertTrue(entradas[2].texto.endswith("ValueError: ação"))

    def test_junta_o_arquivo_anterior_e_aceita_a_falta(self):
        self.assertEqual(registro.ler(self.arquivo), [])
        self.arquivo.write_text(LOG, encoding="utf-8")
        Path(f"{self.arquivo}.1").write_text("2026-12-31 08:00:00,000 INFO antiga\n",
                                             encoding="utf-8")
        self.assertEqual([e.texto for e in registro.ler(self.arquivo)][:2],
                         ["antiga", "YouTube no ar"])

    def test_le_o_que_o_programa_grava(self):
        raiz = logging.getLogger()
        antes, nivel = raiz.handlers[:], raiz.level

        def desfazer():
            for destino in set(raiz.handlers) - set(antes):
                raiz.removeHandler(destino)
                destino.close()
            raiz.setLevel(nivel)
            registro._em_arquivo = None

        self.addCleanup(desfazer)
        registro.configurar(self.arquivo)
        logging.warning("queda em rtmps://fb/rtmp/CHAVE")
        entrada, = registro.ler(self.arquivo)
        self.assertEqual((entrada.nivel, entrada.texto), ("WARNING", "queda em rtmps://***"))

    def test_filtro_ordem_e_texto_copiado(self):
        entradas = registro.interpretar(LOG)
        tudo = tela_logs.escolher(entradas, tela_logs.TUDO)
        self.assertEqual(tudo, entradas[::-1])
        self.assertEqual(len(tela_logs.escolher(entradas, tela_logs.SO_PROBLEMAS)), 2)
        self.assertTrue(tela_logs.como_texto(tudo).startswith(
            "01/01/2027 15:00:09 Informação: YouTube no ar"))


@unittest.skipUnless(os.name == "nt" or os.environ.get("DISPLAY"), "sem tela para o tkinter")
class TesteAba(unittest.TestCase):
    def setUp(self):
        import tkinter
        import tema
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.arquivo = Path(pasta.name) / "agendador.log"
        self.arquivo.write_text(LOG, encoding="utf-8")
        self.raiz = tkinter.Tk()
        self.addCleanup(self.raiz.destroy)
        tema.aplicar(self.raiz)
        self.dialogos = []
        self.aba = tela_logs.AbaLogs(self.raiz, self.arquivo, lambda *a: self.dialogos.append(a))
        self.aba.pack(fill="both", expand=True)
        self.raiz.update()

    def linhas(self):
        return [self.aba.lista.set(i, "texto") for i in self.aba.lista.get_children()]

    def test_mostra_atualiza_e_preserva_a_selecao(self):
        self.assertEqual(self.linhas()[-1], "YouTube no ar")
        escolhida = self.aba.lista.get_children()[1]
        self.aba.lista.selection_set(escolhida)
        with self.arquivo.open("a", encoding="utf-8") as arquivo:
            arquivo.write("2027-01-01 15:21:00,000 INFO nova\n")
        self.aba.atualizar()
        self.assertEqual((len(self.linhas()), self.linhas()[0]), (4, "nova"))
        self.assertEqual(self.aba.lista.selection(), (escolhida,))
        self.aba.copiar()
        self.assertEqual(self.raiz.clipboard_get(),
                         "01/01/2027 15:10:21 ▲  Aviso: ffmpeg Facebook: Error muxing a packet")
        self.aba._detalhes()
        self.assertIn("Error muxing", self.dialogos[0][2])

    def test_filtra_e_para_quando_fica_escondida(self):
        self.aba.filtro.set(tela_logs.SO_PROBLEMAS)
        self.aba.atualizar(forcar=True)
        self.assertEqual(len(self.linhas()), 2)
        self.assertIsNotNone(self.aba._agendada)
        self.aba.pack_forget()
        self.raiz.update()
        self.assertIsNone(self.aba._agendada)


if __name__ == "__main__":
    unittest.main()
