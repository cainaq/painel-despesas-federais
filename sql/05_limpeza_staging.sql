/* =========================================================
   05 - Limpeza do staging
   ---------------------------------------------------------
   Remove aspas literais e caracteres CR (CHAR(13)) que ficam
   grudados nos valores, porque o BULK INSERT sem
   FORMAT = 'CSV' não reconhece as aspas que envolvem os campos.

   Em vez de escrever um REPLACE para cada uma das 47 colunas,
   o script monta o UPDATE a partir de sys.columns, então
   cobre todas as colunas da staging, sejam quantas forem.

   Também remove as linhas vazias do fim dos CSVs.
   ========================================================= */

USE Transparencia;
GO

SET NOCOUNT ON;

-- 1. Limpar aspas e CR em todas as colunas
DECLARE @atribuicoes NVARCHAR(MAX), @sql NVARCHAR(MAX);

SELECT @atribuicoes = STRING_AGG(
           CAST(N'    ' + QUOTENAME(name) + N' = REPLACE(REPLACE('
                + QUOTENAME(name) + N', ''"'', ''''), CHAR(13), '''')' AS NVARCHAR(MAX)),
           N',' + CHAR(13) + CHAR(10))
       WITHIN GROUP (ORDER BY column_id)
FROM sys.columns
WHERE object_id = OBJECT_ID('dbo.stg_execucao');

SET @sql = N'UPDATE dbo.stg_execucao SET' + CHAR(13) + CHAR(10) + @atribuicoes + N';';
EXEC sp_executesql @sql;
PRINT CONCAT('Linhas limpas: ', @@ROWCOUNT);
GO

-- 2. Remover linhas vazias ou sem mês válido (AAAA/MM)
DELETE FROM dbo.stg_execucao
WHERE [Ano e mês do lançamento] IS NULL
   OR LTRIM(RTRIM([Ano e mês do lançamento])) = ''
   OR LTRIM(RTRIM([Ano e mês do lançamento])) NOT LIKE '[0-9][0-9][0-9][0-9]/[0-9][0-9]';
PRINT CONCAT('Linhas removidas: ', @@ROWCOUNT);
GO

-- 3. Conferência: deve retornar 0
SELECT COUNT(*) AS datas_invalidas
FROM dbo.stg_execucao
WHERE TRY_CONVERT(DATE, CONCAT(LEFT([Ano e mês do lançamento],4),'-',RIGHT([Ano e mês do lançamento],2),'-01')) IS NULL;

-- 4. Conferência: deve retornar 0 (nenhuma aspa sobrando no mês)
SELECT COUNT(*) AS aspas_restantes
FROM dbo.stg_execucao
WHERE [Ano e mês do lançamento] LIKE '%"%';
GO
