# 前后对比（BEFORE / AFTER）

> 只列关键改动点，完整代码见仓库实际文件。

## 1. pom.xml

**BEFORE（无任何 RabbitMQ 依赖）**
```xml
<dependencies>
    <dependency>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-web</artifactId>
    </dependency>
    <!-- 无 spring-boot-starter-amqp -->
```

**AFTER**
```xml
    <dependency>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-web</artifactId>
    </dependency>
    <!-- RabbitMQ 消息队列（Spring AMQP） -->
    <dependency>
        <groupId>org.springframework.boot</groupId>
        <artifactId>spring-boot-starter-amqp</artifactId>
    </dependency>
```

`<build>` 下新增：
```xml
<build>
    <finalName>app</finalName>
```

## 2. InboundServiceImpl.confirmInbound

**BEFORE（入库完成后直接返回，无任何通知）**
```java
        // 关联收货单的状态推进
        if (order.getReceiptId() != null) {
            recReceiptOrderMapper.updateStatus(order.getReceiptId(), "STORED");
        }
        return order;
    }
```

**AFTER（事务内发布领域事件，事务提交后异步投递 MQ）**
```java
        // 关联收货单的状态推进
        if (order.getReceiptId() != null) {
            recReceiptOrderMapper.updateStatus(order.getReceiptId(), "STORED");
        }
        // 发布入库完成事件：由 @TransactionalEventListener(AFTER_COMMIT) 在事务提交后异步投递 RabbitMQ
        applicationEventPublisher.publishEvent(new InboundCompletedEvent(this, order));
        return order;
    }
```

新增字段注入：
```java
    private final ApplicationEventPublisher applicationEventPublisher;
```

## 3. application.yaml

**BEFORE**：只有 `spring.datasource` / `spring.data.redis` / `spring.servlet`。

**AFTER**：新增
```yaml
spring:
  rabbitmq:
    host: ${RABBITMQ_HOST:localhost}
    port: ${RABBITMQ_PORT:5672}
    username: ${RABBITMQ_USER:welllog}
    password: ${RABBITMQ_PASSWORD:}
    virtual-host: ${RABBITMQ_VHOST:/}
    listener:
      simple:
        acknowledge-mode: auto
        concurrency: 2
        max-concurrency: 4
```

顶层新增：
```yaml
wms:
  async:
    core-pool-size: 4
    max-pool-size: 8
    queue-capacity: 200
```

## 4. 新增文件（BEFORE 不存在）

### 4.1 RabbitMqConfig —— 交换机/队列/绑定
```java
@Configuration
public class RabbitMqConfig {
    public static final String EXCHANGE = "wms.inbound.exchange";
    public static final String QUEUE = "wms.inbound.completed.queue";
    public static final String ROUTING_KEY = "inbound.completed";

    @Bean public TopicExchange inboundExchange() { return new TopicExchange(EXCHANGE, true, false); }
    @Bean public Queue inboundCompletedQueue() { return QueueBuilder.durable(QUEUE).build(); }
    @Bean public Binding inboundCompletedBinding() {
        return BindingBuilder.bind(inboundCompletedQueue()).to(inboundExchange()).with(ROUTING_KEY);
    }
    @Bean public Jackson2JsonMessageConverter jackson2JsonMessageConverter() {
        return new Jackson2JsonMessageConverter();
    }
}
```

### 4.2 事件监听（事务提交后 + 异步）
```java
@Async("inboundNotifyExecutor")
@TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)
public void onInboundConfirmed(InboundCompletedEvent event) {
    publisher.publish(event.getOrder());
}
```

### 4.3 幂等消费（Redis SETNX 去重）
```java
@RabbitListener(queues = RabbitMqConfig.QUEUE)
public void handle(InboundCompletedMessage message) {
    String key = "mq:inbound:consumed:" + message.getMessageId();
    Boolean first = stringRedisTemplate.opsForValue().setIfAbsent(key, "1", Duration.ofDays(7));
    if (!Boolean.TRUE.equals(first)) {
        log.warn("重复消息，跳过处理 ...");
        return;
    }
    // 业务处理 ...
}
```

## 5. Dockerfile（BEFORE 仓库中不存在任何 Dockerfile）

**AFTER**：根目录新增单阶段 `Dockerfile`（本机打包后 COPY fat-jar），见 [Dockerfile](../Dockerfile)。
