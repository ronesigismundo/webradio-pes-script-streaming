import sys
import tempfile
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import rodizio as r

TERCA, SEXTA = date(2026, 12, 29), date(2027, 1, 1)


class TesteRodizio(unittest.TestCase):
    def setUp(self):
        temporaria = tempfile.TemporaryDirectory()
        self.addCleanup(temporaria.cleanup)
        self.raiz = Path(temporaria.name)
        self.historico = r.Historico(self.raiz / "historico.json")

    def criar(self, pasta, *nomes):
        (self.raiz / pasta).mkdir(parents=True, exist_ok=True)
        for nome in nomes:
            (self.raiz / pasta / nome).touch()

    def exibir(self, terco, dia):
        video = r.escolher_video(self.raiz, terco, dia, self.historico)
        self.historico.registrar(video, datetime.combine(dia, time(15)))
        return video

    def test_misterio_de_cada_dia(self):
        segunda = date(2026, 12, 28)
        self.assertEqual([r.misterio_do_dia(segunda + timedelta(days=n)) for n in range(7)],
                         ["gozosos", "dolorosos", "gloriosos", "luminosos", "dolorosos",
                          "gozosos", "gloriosos"])

    def test_terca_e_sexta_nao_repetem(self):
        self.criar("mariano/dolorosos", "ana.mp4", "bia.mp4", "caio.mp4")
        self.assertEqual(self.exibir("mariano", TERCA).pessoa, "ana")
        self.assertEqual(self.exibir("mariano", SEXTA).pessoa, "bia")

    def test_nunca_usada_vem_primeiro_e_depois_a_mais_antiga(self):
        self.criar("misericordia", "ana.mp4", "bia.mp4", "caio.mp4")
        ordem = [self.exibir("misericordia", TERCA + timedelta(days=n)).pessoa for n in range(5)]
        self.assertEqual(ordem, ["ana", "bia", "caio", "ana", "bia"])

    def test_evita_a_pessoa_anterior_mesmo_em_outra_pasta(self):
        self.criar("mariano/dolorosos", "ana.mp4")
        self.criar("mariano/gloriosos", "Ana.mp4", "bia.mp4")
        self.exibir("mariano", TERCA)
        self.assertEqual(self.exibir("mariano", TERCA + timedelta(days=1)).pessoa, "bia")

    def test_repete_se_nao_houver_alternativa(self):
        self.criar("misericordia", "ana.mp4")
        self.exibir("misericordia", TERCA)
        self.assertEqual(self.exibir("misericordia", SEXTA).pessoa, "ana")

    def test_consultar_nao_altera_o_historico(self):
        self.criar("misericordia", "ana.mp4", "bia.mp4")
        for _ in range(2):
            video = r.escolher_video(self.raiz, "misericordia", TERCA, self.historico)
            self.assertEqual(video.pessoa, "ana")
        self.assertFalse(self.historico.arquivo.exists())

    def test_historico_persiste_sem_deixar_temporario(self):
        self.criar("misericordia", "ana.mp4", "bia.mp4")
        self.exibir("misericordia", TERCA)
        relido = r.Historico(self.historico.arquivo)
        self.assertEqual(r.escolher_video(self.raiz, "misericordia", SEXTA, relido).pessoa, "bia")
        self.assertEqual(relido.ultima_exibicao("misericordia"), datetime.combine(TERCA, time(15)))
        self.assertFalse(self.historico.arquivo.with_suffix(".tmp").exists())

    def test_historico_corrompido_nao_impede(self):
        self.criar("misericordia", "ana.mp4")
        for conteudo in ("{quebrado", "[]", '{"usos": 1}',
                         '{"usos": {}, "ultimos": {"misericordia": {"quando": "x"}}}'):
            self.historico.arquivo.write_text(conteudo, encoding="utf-8")
            historico = r.Historico(self.historico.arquivo)
            self.assertTrue(historico.aviso)
            r.escolher_video(self.raiz, "misericordia", TERCA, historico)

    def test_pasta_vazia_inexistente_ou_nao_escolhida(self):
        self.criar("misericordia", "leia-me.txt")
        for pasta, terco in ((self.raiz, "misericordia"), (self.raiz, "mariano"),
                             ("", "misericordia")):
            with self.assertRaises(r.ErroRodizio):
                r.escolher_video(pasta, terco, TERCA, self.historico)

    def test_video_de_teste_removido_nao_muda_a_ordem(self):
        self.criar("misericordia", "ana.mp4", "bia.mp4", "caio.mp4")
        for n in range(4):
            self.exibir("misericordia", TERCA + timedelta(days=n))
        self.criar("misericordia", "000-teste.mp4")
        teste = self.exibir("misericordia", TERCA + timedelta(days=4))
        self.assertEqual(teste.pessoa, "000-teste")
        teste.caminho.unlink()
        self.assertEqual(self.exibir("misericordia", TERCA + timedelta(days=5)).pessoa, "bia")

    def test_preencher(self):
        self.assertEqual(r.preencher("{data} {misterio} {pessoa} {x}", TERCA, "gozosos", "ana"),
                         "29/12/2026 Gozosos ana {x}")


class TesteAgenda(unittest.TestCase):
    def as_(self, hora, minuto=0, segundo=0):
        return datetime(2026, 12, 29, hora, minuto, segundo)

    def verificar(self, agenda, agora, ultima=None):
        return agenda.verificar(agora, "misericordia", time(15), ultima)

    def test_dispara_uma_vez_por_dia(self):
        agenda = r.Agenda()
        self.assertIsNone(self.verificar(agenda, self.as_(14, 59, 59)))
        self.assertEqual(self.verificar(agenda, self.as_(15)), "disparar")
        self.assertIsNone(self.verificar(agenda, self.as_(15, 1)))
        self.assertEqual(self.verificar(agenda, self.as_(15) + timedelta(days=1)), "disparar")

    def test_tolera_dez_minutos_e_depois_pula(self):
        self.assertEqual(self.verificar(r.Agenda(), self.as_(15, 10)), "disparar")
        agenda = r.Agenda()
        self.assertEqual(self.verificar(agenda, self.as_(15, 10, 1)), "pular")
        self.assertIsNone(self.verificar(agenda, self.as_(15, 11)))

    def test_recarregar_nao_repete_mas_teste_anterior_nao_bloqueia(self):
        self.assertIsNone(self.verificar(r.Agenda(), self.as_(15, 5), self.as_(15, 1)))
        self.assertEqual(self.verificar(r.Agenda(), self.as_(15), self.as_(10)), "disparar")

    def test_horario_invalido(self):
        for texto in ("25:00", "15:3", "5:30", "15", ""):
            with self.assertRaises(ValueError):
                r.ler_horario(texto)
        self.assertEqual(r.ler_horario(" 15:03 "), time(15, 3))


if __name__ == "__main__":
    unittest.main()
