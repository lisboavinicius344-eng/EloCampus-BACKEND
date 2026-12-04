"""Texto do termo de responsabilidade.

Texto do modelo enviado pela equipe (UFOB, Campus Lapa). Para mudar uma
cláusula, edite aqui; ao mudar qualquer texto, mude VERSAO: cada termo
assinado guarda a versão que a pessoa leu. A revisão final do texto cabe a
quem responde pela instituição.
"""

VERSAO = "2026-12-ufob-1"

TITULO = "Termo de responsabilidade pelo empréstimo de equipamentos"

INSTITUICAO = "UNIVERSIDADE FEDERAL DO OESTE DA BAHIA"
UNIDADE = "Campus Lapa · Setor de Tecnologia da Informação"
SISTEMA = "Sistema de Empréstimo de Equipamentos"
LOCAL = "Lapa-BA"
RODAPE = "EloCampus · UFOB – Campus Lapa"

INTRODUCAO = (
    "O responsável declara ter recebido os equipamentos acima em perfeito "
    "estado de funcionamento e compromete-se a:"
)

# (título, texto) de cada cláusula.
CLAUSULAS = (
    ("Guarda e conservação.",
     "Zelar pela guarda e pela conservação dos equipamentos durante todo o "
     "período do empréstimo."),
    ("Uso institucional.",
     "Utilizá-los exclusivamente em atividades acadêmicas ou administrativas "
     "da UFOB, sendo vedados o empréstimo e a cessão a terceiros."),
    ("Prazo de devolução.",
     "Devolvê-los ao Setor de TI até a data prevista, em bom estado e com "
     "todos os acessórios."),
    ("Perda, dano, furto ou roubo.",
     "Comunicar imediatamente ao Setor de TI qualquer ocorrência (com boletim "
     "de ocorrência em caso de furto ou roubo) e responder por danos ou perda "
     "decorrentes de mau uso ou negligência, conforme as normas da UFOB."),
    ("Atraso.",
     "O atraso na devolução suspende a realização de novos empréstimos até a "
     "regularização."),
    ("Proteção de dados.",
     "Os dados pessoais deste termo são tratados exclusivamente para o "
     "controle de empréstimos, nos termos da Lei nº 13.709/2018 (LGPD)."),
)

ACEITE = "Declaro que li, compreendi e concordo com as condições deste termo."

# Como o vínculo aparece no termo (cadastro do solicitante).
VINCULOS = {
    "aluno": "Discente",
    "professor": "Docente",
    "servidor": "Servidor",
    "tecnico": "Técnico",
    "externo": "Externo",
}
