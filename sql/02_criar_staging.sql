/* =========================================================
   02 - Tabela de staging
   ---------------------------------------------------------
   Cria dbo.stg_execucao com EXATAMENTE as colunas do CSV
   original (47 no arquivo de Execução da Despesa), todas como
   NVARCHAR. A conversão de tipo acontece depois, na fato.

   Em vez de digitar os 47 nomes à mão, o script lê a primeira
   linha (cabeçalho) de um dos CSVs da pasta e monta o
   CREATE TABLE a partir dela. Assim:
   - os nomes ficam idênticos ao cabeçalho, com acentos e
     parênteses (o que dispensa o script 04 de renomear);
   - a ordem das colunas bate com a do arquivo, que é o que o
     BULK INSERT do script 03 usa para carregar os dados.

   Requer SQL Server 2022 ou superior (STRING_SPLIT com ordinal).
   Ajuste @pasta para a mesma pasta usada no script 03.
   ========================================================= */

USE Transparencia;
GO

SET NOCOUNT ON;

-- 1. Pasta dos CSVs (mesma do script 03)
DECLARE @pasta NVARCHAR(260) = N'D:\despesasgov\dados\';  -- ajuste se a sua pasta for outra
SET @pasta = @pasta + CASE WHEN RIGHT(@pasta,1)='\' THEN '' ELSE '\' END;

-- 2. Escolher um CSV da pasta para ler o cabeçalho
DECLARE @arquivos TABLE (arquivo NVARCHAR(260), profundidade INT, eh_arquivo INT);
INSERT INTO @arquivos EXEC master.sys.xp_dirtree @pasta, 1, 1;

DECLARE @modelo NVARCHAR(520) =
    @pasta + (SELECT TOP 1 arquivo FROM @arquivos
              WHERE eh_arquivo = 1 AND arquivo LIKE '%.csv'
              ORDER BY arquivo);

IF @modelo IS NULL
BEGIN
    RAISERROR('Nenhum arquivo .csv encontrado na pasta informada.', 16, 1);
    RETURN;
END

-- 3. Ler o arquivo inteiro e separar a primeira linha (cabeçalho).
--    SINGLE_CLOB lê o texto na página de código do banco
--    (Latin1 / 1252), a mesma dos arquivos do Portal.
DECLARE @conteudo NVARCHAR(MAX), @sql NVARCHAR(MAX);

SET @sql = N'SELECT @saida = BulkColumn FROM OPENROWSET(BULK '
         + QUOTENAME(@modelo, '''') + N', SINGLE_CLOB) AS arquivo;';
EXEC sp_executesql @sql, N'@saida NVARCHAR(MAX) OUTPUT', @saida = @conteudo OUTPUT;

DECLARE @cabecalho NVARCHAR(MAX) = LEFT(@conteudo, CHARINDEX(CHAR(10), @conteudo) - 1);
SET @cabecalho = REPLACE(REPLACE(@cabecalho, CHAR(13), ''), '"', '');

-- 4. Montar a lista de colunas na ordem do arquivo
DECLARE @colunas NVARCHAR(MAX);

SELECT @colunas = STRING_AGG(
           CAST(N'    ' + QUOTENAME(LTRIM(RTRIM(value))) + N' NVARCHAR(500)' AS NVARCHAR(MAX)),
           N',' + CHAR(13) + CHAR(10))
       WITHIN GROUP (ORDER BY ordinal)
FROM STRING_SPLIT(@cabecalho, ';', 1);

-- 5. Recriar a tabela de staging
IF OBJECT_ID('dbo.stg_execucao','U') IS NOT NULL
    DROP TABLE dbo.stg_execucao;

SET @sql = N'CREATE TABLE dbo.stg_execucao (' + CHAR(13) + CHAR(10)
         + @colunas + CHAR(13) + CHAR(10) + N');';
PRINT @sql;               -- mostra o CREATE TABLE gerado, para conferência
EXEC sp_executesql @sql;
GO

-- 6. Conferência: deve listar as 47 colunas, na ordem do CSV
SELECT column_id, name
FROM sys.columns
WHERE object_id = OBJECT_ID('dbo.stg_execucao')
ORDER BY column_id;
GO
