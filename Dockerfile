# ===== 阶段一：构建 =====
# 使用带 Maven 的 JDK 17 镜像完成依赖解析与打包
FROM maven:3.9-eclipse-temurin-17 AS builder
WORKDIR /build

# 先拷贝 pom.xml 提前解析依赖，充分利用 Docker 层缓存
COPY pom.xml .
RUN mvn -B -q dependency:go-offline

# 再拷贝源码并打包（跳过测试，容器内不连测试环境）
COPY src ./src
RUN mvn -B -q clean package -DskipTests

# ===== 阶段二：运行 =====
# 仅保留 JRE，镜像更小、攻击面更小
FROM eclipse-temurin:17-jre
WORKDIR /app

# 从构建阶段复制可执行 fat-jar（pom 中 finalName=app）
COPY --from=builder /build/target/app.jar app.jar

EXPOSE 8088
ENV TZ=Asia/Shanghai

# 通过环境变量注入数据库/Redis/RabbitMQ 连接信息，避免把密钥写进镜像
ENTRYPOINT ["java", "-jar", "app.jar"]
