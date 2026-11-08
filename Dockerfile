FROM eclipse-temurin:17-jre
WORKDIR /app
COPY target/*.jar app.jar
EXPOSE 8088
ENV TZ=Asia/Shanghai
ENTRYPOINT ["java","-jar","app.jar"]
