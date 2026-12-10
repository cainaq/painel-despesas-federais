"""
Validação da carga: CSVs originais × tabela fato no SQL Server
==============================================================

Confere, por dois caminhos independentes, se a tabela dbo.fato_despesa
tem exatamente os mesmos dados dos CSVs de Execução da Despesa baixados
do Portal da Transparência:

1. Lê os CSVs diretamente com pandas, sem passar pelo SQL Server.
2. Lê a tabela fato com uma consulta SQL.
3. Compara, mês a mês, a quantidade de linhas e os totais empenhado,
   liquidado e pago.

Também verifica a qualidade dos arquivos de origem:
- valores que não convertem para número;
- meses que aparecem em mais de um arquivo (carga em dobro);
- linhas duplicadas.

Uso:
    pip install pandas sqlalchemy pyodbc
    python python/validacao_despesas.py

O script termina com código de saída 0 se tudo bater e 1 se encontrar
qualquer diferença, para poder ser usado em uma automação.
"""

import sys
from decimal import Decimal
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine

# ---------------------------------------------------------------------------
# Configuração: ajuste a pasta dos CSVs e o servidor
# ---------------------------------------------------------------------------
PASTA_CSV = Path(r"D:\despesasgov\dados")  # ajuste se a sua pasta for outra
SERVIDOR = "localhost"
BANCO = "Transparencia"

COL_MES = "Ano e mês do lançamento"
COLS_VALOR = {
    "Valor Empenhado (R$)": "empenhado",
    "Valor Liquidado (R$)": "liquidado",
    "Valor Pago (R$)": "pago",
}
TOLERANCIA = Decimal("0.00")  # diferença aceita em R$: nenhuma


def para_decimal(texto):
    """Converte '1.234.567,89' em Decimal('1234567.89'). Vazio vira None."""
    if texto is None or pd.isna(texto):
        return None
    texto = str(texto).strip().replace('"', "")
    if texto == "":
        return None
    try:
        return Decimal(texto.replace(".", "").replace(",", "."))
    except ArithmeticError:
        return "ERRO"


def ler_csvs(pasta):
    """Lê todos os CSVs da pasta como texto, do jeito que vêm do Portal."""
    arquivos = sorted(pasta.glob("*.csv"))
    if not arquivos:
        sys.exit(f"Nenhum CSV encontrado em {pasta}")

    partes = []
    for arquivo in arquivos:
        df = pd.read_csv(arquivo, sep=";", encoding="cp1252", dtype=str,
                         keep_default_na=False)
        df["arquivo"] = arquivo.name
        partes.append(df)
        print(f"  {arquivo.name}: {len(df):,} linhas".replace(",", "."))
    return pd.concat(partes, ignore_index=True)


def preparar_origem(bruto):
    """Aplica as mesmas regras da carga SQL: só linhas com mês AAAA/MM válido."""
    mes_texto = bruto[COL_MES].str.strip().str.replace('"', "", regex=False)
    validas = mes_texto.str.fullmatch(r"\d{4}/\d{2}")
    df = bruto[validas].copy()
    df["mes"] = pd.to_datetime(mes_texto[validas].str.replace("/", "-") + "-01")

    erros_conversao = 0
    for coluna, nome in COLS_VALOR.items():
        convertidos = df[coluna].map(para_decimal)
        erros_conversao += int((convertidos == "ERRO").sum())
        df[nome] = convertidos.where(convertidos != "ERRO", None)
    return df, erros_conversao


def somar(serie):
    return sum((v for v in serie if v is not None), Decimal("0"))


def resumo_mensal_origem(df):
    linhas = []
    for mes, grupo in df.groupby("mes"):
        linhas.append({
            "mes": mes,
            "linhas": len(grupo),
            **{nome: somar(grupo[nome]) for nome in COLS_VALOR.values()},
        })
    return pd.DataFrame(linhas).set_index("mes")


def resumo_mensal_banco():
    engine = create_engine(
        f"mssql+pyodbc://@{SERVIDOR}/{BANCO}"
        "?driver=ODBC+Driver+18+for+SQL+Server"
        "&trusted_connection=yes&TrustServerCertificate=yes"
    )
    consulta = """
        SELECT mes_referencia AS mes,
               COUNT(*)                                     AS linhas,
               CAST(SUM(valor_empenhado) AS DECIMAL(20,2)) AS empenhado,
               CAST(SUM(valor_liquidado) AS DECIMAL(20,2)) AS liquidado,
               CAST(SUM(valor_pago)      AS DECIMAL(20,2)) AS pago
        FROM dbo.fato_despesa
        GROUP BY mes_referencia
    """
    df = pd.read_sql(consulta, engine, parse_dates=["mes"], coerce_float=False).set_index("mes")
    for nome in COLS_VALOR.values():
        df[nome] = df[nome].map(lambda v: Decimal(str(v)) if v is not None else Decimal("0"))
    return df


def brl(valor):
    texto = f"{valor:,.2f}"
    return "R$ " + texto.replace(",", "X").replace(".", ",").replace("X", ".")


def milhar(n):
    return f"{n:,}".replace(",", ".")


def main():
    problemas = []

    print(f"Lendo CSVs de {PASTA_CSV}")
    bruto = ler_csvs(PASTA_CSV)
    origem, erros_conversao = preparar_origem(bruto)

    # Qualidade da origem
    meses_por_arquivo = origem.groupby("mes")["arquivo"].nunique()
    meses_repetidos = meses_por_arquivo[meses_por_arquivo > 1]
    duplicadas = int(bruto.drop(columns="arquivo").duplicated().sum())

    print("\nLendo a tabela fato no SQL Server")
    banco = resumo_mensal_banco()
    csv = resumo_mensal_origem(origem)

    # Comparação mês a mês
    comparacao = csv.join(banco, lsuffix="_csv", rsuffix="_sql", how="outer")
    print("\nComparação mês a mês (CSV × SQL)")
    print(f"{'Mês':<9}{'Linhas CSV':>12}{'Linhas SQL':>12}{'Dif. pago':>22}")
    for mes, linha in comparacao.iterrows():
        l_csv = 0 if pd.isna(linha["linhas_csv"]) else int(linha["linhas_csv"])
        l_sql = 0 if pd.isna(linha["linhas_sql"]) else int(linha["linhas_sql"])
        dif = {}
        for nome in COLS_VALOR.values():
            v_csv = linha[f"{nome}_csv"] if isinstance(linha[f"{nome}_csv"], Decimal) else Decimal("0")
            v_sql = linha[f"{nome}_sql"] if isinstance(linha[f"{nome}_sql"], Decimal) else Decimal("0")
            dif[nome] = v_sql - v_csv
        print(f"{mes:%Y-%m}  {milhar(l_csv):>12}{milhar(l_sql):>12}{brl(dif['pago']):>22}")
        if l_csv != l_sql:
            problemas.append(f"{mes:%Y-%m}: {l_csv} linhas no CSV e {l_sql} no SQL")
        for nome, valor in dif.items():
            if abs(valor) > TOLERANCIA:
                problemas.append(f"{mes:%Y-%m}: diferença de {brl(valor)} no valor {nome}")

    total_csv = somar(origem["pago"])
    total_sql = sum(banco["pago"], Decimal("0"))

    # Relatório final
    print("\nResumo da validação")
    verificacoes = [
        ("Linhas (CSV × fato)", f"{milhar(len(origem))} × {milhar(int(banco['linhas'].sum()))}",
         len(origem) == int(banco["linhas"].sum())),
        ("Valores que não convertem para número", str(erros_conversao), erros_conversao == 0),
        ("Meses carregados em mais de um arquivo", str(len(meses_repetidos)), meses_repetidos.empty),
        ("Linhas duplicadas nos CSVs", str(duplicadas), duplicadas == 0),
        ("Total pago no CSV", brl(total_csv), True),
        ("Total pago no SQL", brl(total_sql), abs(total_sql - total_csv) <= TOLERANCIA),
    ]
    for nome, resultado, ok in verificacoes:
        print(f"  [{'OK' if ok else 'FALHA'}] {nome}: {resultado}")
        if not ok and nome != "Total pago no SQL":
            problemas.append(f"{nome}: {resultado}")
    if abs(total_sql - total_csv) > TOLERANCIA:
        problemas.append(f"Total pago diferente: {brl(total_sql - total_csv)}")

    if problemas:
        print("\nForam encontradas diferenças:")
        for p in problemas:
            print(f"  - {p}")
        sys.exit(1)
    print("\nValidação concluída: os CSVs e a tabela fato batem.")


if __name__ == "__main__":
    main()
