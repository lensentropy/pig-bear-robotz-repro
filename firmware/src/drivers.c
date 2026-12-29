/*
 * drivers.c — minimal register-level STM32F103VET6 board support for the
 * PIG-BEAR blue board.  No vendor HAL; only the peripherals used by main.c.
 *
 * WARNING: register-level code below compiles for thumb-freestanding-eabi but
 * has NOT been run on a real board.  See docs/firmware.md for the verified /
 * unverified boundary.
 */
#include "drivers.h"

#include <stddef.h>
#include <stdint.h>

#include "board.h"

#define REG32(addr) (*(volatile uint32_t *)(uintptr_t)(addr))

/* ---- memory map ----------------------------------------------------------- */
#define FLASH_ACR_ADDR   0x40022000u
#define RCC_BASE         0x40021000u
#define AFIO_BASE        0x40010000u
#define GPIOA_BASE       0x40010800u
#define GPIOB_BASE       0x40010C00u
#define GPIOC_BASE       0x40011000u
#define USART1_BASE      0x40013800u
#define USART2_BASE      0x40004400u
#define I2C1_BASE        0x40005400u
#define I2C2_BASE        0x40005800u
#define ADC1_BASE        0x40012400u
#define TIM3_BASE        0x40000400u
#define SPI1_BASE        0x40013000u
#define CAN1_BASE        0x40006400u
#define IWDG_BASE        0x40003000u
#define SYSTICK_BASE     0xE000E010u
#define NVIC_ISER1_ADDR  0xE000E104u

/* RCC */
#define RCC_CR           REG32(RCC_BASE + 0x00u)
#define RCC_CFGR         REG32(RCC_BASE + 0x04u)
#define RCC_AHBENR       REG32(RCC_BASE + 0x14u)
#define RCC_APB2ENR      REG32(RCC_BASE + 0x18u)
#define RCC_APB1ENR      REG32(RCC_BASE + 0x1Cu)
#define FLASH_ACR        REG32(FLASH_ACR_ADDR)
/* AFIO */
#define AFIO_MAPR        REG32(AFIO_BASE + 0x04u)
/* SysTick */
#define SYST_CTRL        REG32(SYSTICK_BASE + 0x00u)
#define SYST_LOAD        REG32(SYSTICK_BASE + 0x04u)
#define SYST_VAL         REG32(SYSTICK_BASE + 0x08u)
/* IWDG */
#define IWDG_KR          REG32(IWDG_BASE + 0x00u)
#define IWDG_PR          REG32(IWDG_BASE + 0x04u)
#define IWDG_RLR         REG32(IWDG_BASE + 0x08u)
#define IWDG_SR          REG32(IWDG_BASE + 0x0Cu)

/* USART */
#define USART1_SR        REG32(USART1_BASE + 0x00u)
#define USART1_DR        REG32(USART1_BASE + 0x04u)
#define USART1_BRR       REG32(USART1_BASE + 0x08u)
#define USART1_CR1       REG32(USART1_BASE + 0x0Cu)
#define USART2_SR        REG32(USART2_BASE + 0x00u)
#define USART2_DR        REG32(USART2_BASE + 0x04u)
#define USART2_BRR       REG32(USART2_BASE + 0x08u)
#define USART2_CR1       REG32(USART2_BASE + 0x0Cu)

/* GPIO register offsets */
#define GPIO_CRL         0x00u
#define GPIO_CRH         0x04u
#define GPIO_IDR         0x08u
#define GPIO_ODR         0x0Cu
#define GPIO_BSRR        0x10u
#define GPIO_BRR         0x14u

/* ADC1 */
#define ADC1_SR          REG32(ADC1_BASE + 0x00u)
#define ADC1_CR1         REG32(ADC1_BASE + 0x04u)
#define ADC1_CR2         REG32(ADC1_BASE + 0x08u)
#define ADC1_SMPR2       REG32(ADC1_BASE + 0x10u)
#define ADC1_SQR1        REG32(ADC1_BASE + 0x2Cu)
#define ADC1_SQR3        REG32(ADC1_BASE + 0x34u)
#define ADC1_DR          REG32(ADC1_BASE + 0x4Cu)

/* TIM3 */
#define TIM3_CR1         REG32(TIM3_BASE + 0x00u)
#define TIM3_DIER        REG32(TIM3_BASE + 0x0Cu)
#define TIM3_SR          REG32(TIM3_BASE + 0x10u)
#define TIM3_EGR         REG32(TIM3_BASE + 0x14u)
#define TIM3_CCMR1       REG32(TIM3_BASE + 0x18u)
#define TIM3_CCMR2       REG32(TIM3_BASE + 0x1Cu)
#define TIM3_CCER        REG32(TIM3_BASE + 0x20u)
#define TIM3_CNT         REG32(TIM3_BASE + 0x24u)
#define TIM3_PSC         REG32(TIM3_BASE + 0x28u)
#define TIM3_ARR         REG32(TIM3_BASE + 0x2Cu)
#define TIM3_CCR1        REG32(TIM3_BASE + 0x34u)
#define TIM3_CCR2        REG32(TIM3_BASE + 0x38u)
#define TIM3_CCR3        REG32(TIM3_BASE + 0x3Cu)
#define TIM3_CCR4        REG32(TIM3_BASE + 0x40u)

/* SPI1 */
#define SPI1_CR1         REG32(SPI1_BASE + 0x00u)

/* CAN1 */
#define CAN_MCR          REG32(CAN1_BASE + 0x00u)
#define CAN_MSR          REG32(CAN1_BASE + 0x04u)
#define CAN_TSR          REG32(CAN1_BASE + 0x08u)
#define CAN_BTR          REG32(CAN1_BASE + 0x1Cu)
#define CAN_FMR          REG32(CAN1_BASE + 0x200u)
#define CAN_FM1R         REG32(CAN1_BASE + 0x204u)
#define CAN_FS1R         REG32(CAN1_BASE + 0x20Cu)
#define CAN_FFA1R        REG32(CAN1_BASE + 0x214u)
#define CAN_FA1R         REG32(CAN1_BASE + 0x21Cu)
#define CAN_FR1_0        REG32(CAN1_BASE + 0x240u)
#define CAN_FR2_0        REG32(CAN1_BASE + 0x244u)

/* ---- clock state ---------------------------------------------------------- */
static uint32_t s_sysclk_hz = 8000000u;
static uint32_t s_pclk1_hz = 8000000u;
static uint32_t s_pclk2_hz = 8000000u;
static uint32_t s_tim3_clk_hz = 8000000u;

static void clock_init(void)
{
    /* Flash: prefetch + 2 wait states (required for 48..72 MHz). */
    FLASH_ACR = 0x12u;

    RCC_CR |= (1u << 0); /* HSION */
    for (uint32_t t = 0; t < 0x20000u && !(RCC_CR & (1u << 1)); ++t) {
    }

    /* Program prescalers before starting HSE/PLL.  Keeping these settings on
     * the HSI fallback path is essential: PPRE1=/2 means the real PCLK1 is
     * 4 MHz, not the 8 MHz reset value.  HPRE=/1, PPRE1=/2, PPRE2=/1,
     * ADCPRE=/6, PLLSRC=HSE, PLLMUL=x9. */
    RCC_CFGR = (RCC_CFGR & ~((0xFu << 4) | (0x7u << 8) | (0x7u << 11) |
                             (0x3u << 14) | (1u << 16) | (0xFu << 18))) |
               (0u << 4) | (4u << 8) | (0u << 11) | (2u << 14) |
               (1u << 16) | (7u << 18);

    RCC_CR |= (1u << 16); /* HSEON */
    for (uint32_t t = 0; t < 0x40000u && !(RCC_CR & (1u << 17)); ++t) {
    }
    if (RCC_CR & (1u << 17)) {
        RCC_CR |= (1u << 24); /* PLLON */
        for (uint32_t t = 0; t < 0x40000u && !(RCC_CR & (1u << 25)); ++t) {
        }
        if (RCC_CR & (1u << 25)) {
            RCC_CFGR = (RCC_CFGR & ~3u) | 2u; /* SW = PLL */
            for (uint32_t t = 0; t < 0x40000u && ((RCC_CFGR >> 2) & 3u) != 2u; ++t) {
            }
            if (((RCC_CFGR >> 2) & 3u) == 2u) {
                s_sysclk_hz = BOARD_SYSCLK_HZ;
                s_pclk1_hz = BOARD_APB1_HZ;
                s_pclk2_hz = BOARD_APB2_HZ;
                s_tim3_clk_hz = BOARD_APB1_HZ * 2u; /* APB1 prescaler != 1 -> x2 */
            }
        }
    }
    if (((RCC_CFGR >> 2) & 3u) != 2u) {
        /* HSE/PLL failure fallback: force SW=HSI and rely on the prescalers
         * programmed above (PCLK1=4 MHz, PCLK2=8 MHz, TIM3=8 MHz). */
        RCC_CFGR &= ~3u;
        for (uint32_t t = 0; t < 0x40000u && ((RCC_CFGR >> 2) & 3u) != 0u; ++t) {
        }
        s_sysclk_hz = 8000000u;
        s_pclk1_hz = 4000000u;
        s_pclk2_hz = 8000000u;
        s_tim3_clk_hz = 8000000u;
    }

    RCC_APB2ENR |= (1u << 0) | (1u << 2) | (1u << 3) | (1u << 4) | /* AFIO IOPA IOPB IOPC */
                   (1u << 9) | (1u << 12) | (1u << 14);           /* ADC1 SPI1 USART1 */
    RCC_APB1ENR |= (1u << 1) | (1u << 17) | (1u << 21) | (1u << 22) |
                   (1u << 25) | (1u << 27) | (1u << 28);          /* TIM3 USART2 I2C1 I2C2 CAN1 BKP PWR */
    (void)RCC_APB2ENR;
    (void)RCC_APB1ENR;
}

/* ---- GPIO helpers --------------------------------------------------------- */
static void gpio_mode(uint32_t base, uint8_t pin, uint32_t cfg)
{
    const uint32_t reg = base + ((pin < 8u) ? GPIO_CRL : GPIO_CRH);
    const uint32_t shift = (uint32_t)(pin & 7u) * 4u;
    uint32_t v = REG32(reg);
    v &= ~(0xFu << shift);
    v |= (cfg & 0xFu) << shift;
    REG32(reg) = v;
}

static void gpio_set(uint32_t base, uint8_t pin)
{
    REG32(base + GPIO_BSRR) = 1u << pin;
}

static void gpio_reset(uint32_t base, uint8_t pin)
{
    REG32(base + GPIO_BSRR) = 1u << (pin + 16u);
}

static void gpio_init_all(void)
{
    /* SWD PA13/PA14 and USB PA11/PA12 keep their reset state (untouched). */

    /* CAN1 remapped: PB9 TX AF-PP, PB8 RX floating input */
    gpio_mode(GPIOB_BASE, BOARD_PIN_CAN1_TX, 0xBu);
    gpio_mode(GPIOB_BASE, BOARD_PIN_CAN1_RX, 0x4u);

    /* I2C1 PB6/PB7, I2C2 PB10/PB11: AF open-drain 50 MHz */
    gpio_mode(GPIOB_BASE, BOARD_PIN_I2C1_SCL, 0xFu);
    gpio_mode(GPIOB_BASE, BOARD_PIN_I2C1_SDA, 0xFu);
    gpio_mode(GPIOB_BASE, BOARD_PIN_I2C2_SCL, 0xFu);
    gpio_mode(GPIOB_BASE, BOARD_PIN_I2C2_SDA, 0xFu);

    /* USART1 PA9 TX AF-PP / PA10 RX floating; USART2 PA2 TX / PA3 RX */
    gpio_mode(GPIOA_BASE, BOARD_PIN_USART1_TX, 0xBu);
    gpio_mode(GPIOA_BASE, BOARD_PIN_USART1_RX, 0x4u);
    gpio_mode(GPIOA_BASE, BOARD_PIN_USART2_TX, 0xBu);
    gpio_mode(GPIOA_BASE, BOARD_PIN_USART2_RX, 0x4u);

    /* SPI1 SCK PA5 / MOSI PA7 AF-PP; CS PA4, DC PB0, RST PB1, BL PB5 GPIO out */
    gpio_mode(GPIOA_BASE, BOARD_PIN_LCD_SCK, 0xBu);
    gpio_mode(GPIOA_BASE, BOARD_PIN_LCD_MOSI, 0xBu);
    gpio_mode(GPIOA_BASE, BOARD_PIN_LCD_CS, 0x2u);
    gpio_mode(GPIOB_BASE, BOARD_PIN_LCD_DC, 0x2u);
    gpio_mode(GPIOB_BASE, BOARD_PIN_LCD_RST, 0x2u);
    gpio_mode(GPIOB_BASE, BOARD_PIN_LCD_BL, 0x2u);
    gpio_set(GPIOA_BASE, BOARD_PIN_LCD_CS);
    gpio_reset(GPIOB_BASE, BOARD_PIN_LCD_DC);
    gpio_set(GPIOB_BASE, BOARD_PIN_LCD_RST);
    gpio_reset(GPIOB_BASE, BOARD_PIN_LCD_BL);

    /* ADC inputs PA0 / PA1 analog */
    gpio_mode(GPIOA_BASE, BOARD_PIN_MQ2_ADC, 0x0u);
    gpio_mode(GPIOA_BASE, BOARD_PIN_VBAT_ADC, 0x0u);

    /* TIM3 full remap outputs PC6..PC9 AF-PP */
    gpio_mode(GPIOC_BASE, BOARD_PIN_SUSP_FL, 0xBu);
    gpio_mode(GPIOC_BASE, BOARD_PIN_SUSP_FR, 0xBu);
    gpio_mode(GPIOC_BASE, BOARD_PIN_SUSP_RL, 0xBu);
    gpio_mode(GPIOC_BASE, BOARD_PIN_SUSP_RR, 0xBu);

    /* Keys PB12 / PB13 input pull-up */
    gpio_mode(GPIOB_BASE, BOARD_PIN_KEY1, 0x8u);
    gpio_mode(GPIOB_BASE, BOARD_PIN_KEY2, 0x8u);
    gpio_set(GPIOB_BASE, BOARD_PIN_KEY1);
    gpio_set(GPIOB_BASE, BOARD_PIN_KEY2);

    /* Status LED PC13 push-pull, active low -> off */
    gpio_mode(GPIOC_BASE, BOARD_PIN_LED_STAT, 0x2u);
    gpio_set(GPIOC_BASE, BOARD_PIN_LED_STAT);
}

/* ---- SysTick / time base -------------------------------------------------- */
volatile uint32_t g_systick_ms = 0;

void SysTick_Handler(void)
{
    g_systick_ms++;
}

void hw_systick_init(void)
{
    SYST_LOAD = (s_sysclk_hz / 1000u) - 1u;
    SYST_VAL = 0u;
    SYST_CTRL = 7u; /* CLKSOURCE | TICKINT | ENABLE */
}

uint32_t hw_millis(void)
{
    return g_systick_ms;
}

void hw_delay_ms(uint32_t ms)
{
    const uint32_t start = hw_millis();
    while ((uint32_t)(hw_millis() - start) < ms) {
    }
}

/* ---- USART1 (ESP32 / debug), interrupt-driven RX + TX rings --------------- */
#define UART_RING_SIZE 512u
#define UART_RING_MASK (UART_RING_SIZE - 1u)

static volatile uint8_t s_rx_buf[UART_RING_SIZE];
static volatile uint16_t s_rx_head = 0, s_rx_tail = 0;
static volatile uint8_t s_tx_buf[UART_RING_SIZE];
static volatile uint16_t s_tx_head = 0, s_tx_tail = 0;

uint32_t hw_uart1_init(void)
{
    const uint32_t brr = (s_pclk2_hz + BOARD_USART1_BAUD / 2u) / BOARD_USART1_BAUD;
    USART1_BRR = brr;
    /* UE | TE | RE | RXNEIE */
    USART1_CR1 = (1u << 13) | (1u << 3) | (1u << 2) | (1u << 5);
    REG32(NVIC_ISER1_ADDR) = (1u << (37u - 32u)); /* USART1_IRQn = 37 */
    return brr;
}

void hw_uart2_init(void)
{
    /* USART2 is clocked from APB1 (PCLK1), not APB2. */
    const uint32_t brr = (s_pclk1_hz + BOARD_USART2_BAUD / 2u) / BOARD_USART2_BAUD;
    USART2_BRR = brr;
    USART2_CR1 = (1u << 13) | (1u << 3) | (1u << 2); /* UE | TE | RE */
}

void USART1_IRQHandler(void)
{
    const uint32_t sr = USART1_SR;
    if (sr & ((1u << 5) | (1u << 3) | (1u << 2))) { /* RXNE / ORE / NE: read SR then DR clears */
        const uint8_t b = (uint8_t)(USART1_DR & 0xFFu);
        if (sr & (1u << 5)) {
            const uint16_t next = (uint16_t)((s_rx_head + 1u) & UART_RING_MASK);
            if (next != s_rx_tail) {
                s_rx_buf[s_rx_head] = b;
                s_rx_head = next;
            }
        }
    }
    if ((sr & (1u << 7)) && (USART1_CR1 & (1u << 7))) { /* TXE & TXEIE */
        if (s_tx_tail != s_tx_head) {
            USART1_DR = s_tx_buf[s_tx_tail];
            s_tx_tail = (uint16_t)((s_tx_tail + 1u) & UART_RING_MASK);
        } else {
            USART1_CR1 &= ~(1u << 7); /* nothing left: disable TXE interrupt */
        }
    }
}

bool hw_uart1_write(const uint8_t *data, size_t len)
{
    if (data == NULL && len > 0u) {
        return false;
    }
    const uint16_t head = s_tx_head;
    const uint16_t tail = s_tx_tail;
    const uint16_t used = (uint16_t)((head - tail) & UART_RING_MASK);
    const uint16_t free_space = (uint16_t)(UART_RING_SIZE - 1u - used);
    if (len > (size_t)free_space) {
        return false;
    }
    uint16_t h = head;
    for (size_t i = 0; i < len; ++i) {
        s_tx_buf[h] = data[i];
        h = (uint16_t)((h + 1u) & UART_RING_MASK);
    }
    s_tx_head = h;
    USART1_CR1 |= (1u << 7); /* TXEIE: kick the ISR (also fires if TXE already set) */
    return true;
}

bool hw_uart1_rx_pop(uint8_t *out)
{
    if (out == NULL || s_rx_head == s_rx_tail) {
        return false;
    }
    *out = s_rx_buf[s_rx_tail];
    s_rx_tail = (uint16_t)((s_rx_tail + 1u) & UART_RING_MASK);
    return true;
}

bool hw_uart1_tx_busy(void)
{
    return s_tx_head != s_tx_tail;
}

/* ---- I2C ------------------------------------------------------------------ */
#define I2C_CR1_PE      0x0001u
#define I2C_CR1_START   0x0100u
#define I2C_CR1_STOP    0x0200u
#define I2C_CR1_ACK     0x0400u
#define I2C_SR1_SB      0x0001u
#define I2C_SR1_ADDR    0x0002u
#define I2C_SR1_BTF     0x0004u
#define I2C_SR1_RXNE    0x0040u
#define I2C_SR1_TXE     0x0080u
#define I2C_SR1_AF      0x0400u
#define I2C_SPIN        150000u

static uint32_t i2c_base(uint8_t bus)
{
    return (bus == 0u) ? I2C1_BASE : I2C2_BASE;
}

static bool i2c_wait(uint32_t base, uint32_t mask)
{
    for (uint32_t t = 0; t < I2C_SPIN; ++t) {
        if (REG32(base + 0x14u) & mask) {
            return true;
        }
    }
    return false;
}

static void i2c_init_bus(uint32_t base)
{
    REG32(base + 0x00u) &= ~I2C_CR1_PE;
    REG32(base + 0x04u) = s_pclk1_hz / 1000000u;             /* FREQ in MHz (36) */
    uint32_t ccr = s_pclk1_hz / (2u * BOARD_I2C1_HZ);        /* Sm 100 kHz */
    if (ccr < 4u) {
        ccr = 4u;
    }
    REG32(base + 0x1Cu) = ccr;
    REG32(base + 0x20u) = (s_pclk1_hz / 1000000u) + 1u;      /* TRISE */
    REG32(base + 0x00u) = I2C_CR1_PE | I2C_CR1_ACK;
}

static void i2c_stop(uint32_t base)
{
    REG32(base + 0x00u) |= I2C_CR1_STOP;
}

static void i2c_clear_af(uint32_t base)
{
    REG32(base + 0x14u) &= ~I2C_SR1_AF;
}

static bool i2c_wait_idle(uint32_t base)
{
    for (uint32_t t = 0; t < I2C_SPIN; ++t) {
        if (!(REG32(base + 0x18u) & 0x0002u)) { /* SR2 BUSY */
            return true;
        }
    }
    return false;
}

/* Issues START + address.  For a single-byte read, ACK must be cleared
 * before ADDR is cleared (STM32F1 RM0008 master-receiver sequence); the
 * caller then only has to program STOP, wait RXNE and read DR. */
static bool i2c_start(uint32_t base, uint8_t addr7, bool read, bool single_read)
{
    uint32_t cr1 = REG32(base + 0x00u);
    cr1 |= I2C_CR1_START | I2C_CR1_ACK;
    REG32(base + 0x00u) = cr1;
    if (!i2c_wait(base, I2C_SR1_SB)) {
        REG32(base + 0x00u) &= ~I2C_CR1_START;
        return false;
    }
    REG32(base + 0x10u) = (uint32_t)(((uint32_t)addr7 << 1) | (read ? 1u : 0u));
    for (uint32_t t = 0; t < I2C_SPIN; ++t) {
        const uint32_t sr1 = REG32(base + 0x14u);
        if (sr1 & I2C_SR1_AF) {
            i2c_clear_af(base);
            return false;
        }
        if (sr1 & I2C_SR1_ADDR) {
            if (single_read) {
                /* NACK this byte: clear ACK before clearing ADDR. */
                REG32(base + 0x00u) &= ~I2C_CR1_ACK;
            }
            /* Clear ADDR by reading SR1 then SR2. */
            (void)REG32(base + 0x14u);
            (void)REG32(base + 0x18u);
            return true;
        }
    }
    return false;
}

static bool i2c_write_bytes(uint32_t base, const uint8_t *data, uint8_t len)
{
    for (uint8_t i = 0; i < len; ++i) {
        if (!i2c_wait(base, I2C_SR1_TXE)) {
            return false;
        }
        if (REG32(base + 0x14u) & I2C_SR1_AF) {
            i2c_clear_af(base);
            return false;
        }
        REG32(base + 0x10u) = data[i];
    }
    if (!i2c_wait(base, I2C_SR1_BTF)) {
        return false;
    }
    if (REG32(base + 0x14u) & I2C_SR1_AF) {
        i2c_clear_af(base);
        return false;
    }
    return true;
}

/* Master receiver for len >= 1.  len == 1 expects i2c_start(..., true) to
 * have NACKed the byte already; len >= 2 uses the BTF/2-byte tail sequence. */
static bool i2c_read_bytes(uint32_t base, uint8_t *data, uint8_t len)
{
    if (data == NULL || len == 0u) {
        return false;
    }
    if (len == 1u) {
        uint32_t cr1 = REG32(base + 0x00u);
        cr1 &= ~I2C_CR1_ACK;
        cr1 |= I2C_CR1_STOP;
        REG32(base + 0x00u) = cr1;
        if (!i2c_wait(base, I2C_SR1_RXNE)) {
            return false;
        }
        data[0] = (uint8_t)(REG32(base + 0x10u) & 0xFFu);
        return true;
    }
    for (uint8_t i = 0; i + 2u < len; ++i) {
        if (!i2c_wait(base, I2C_SR1_RXNE)) {
            return false;
        }
        data[i] = (uint8_t)(REG32(base + 0x10u) & 0xFFu);
    }
    /* Two bytes remain: wait until DR and shift register are both full. */
    if (!i2c_wait(base, I2C_SR1_BTF)) {
        return false;
    }
    uint32_t cr1 = REG32(base + 0x00u);
    cr1 &= ~I2C_CR1_ACK;
    cr1 |= I2C_CR1_STOP;
    REG32(base + 0x00u) = cr1;
    data[len - 2u] = (uint8_t)(REG32(base + 0x10u) & 0xFFu);
    if (!i2c_wait(base, I2C_SR1_RXNE)) {
        return false;
    }
    data[len - 1u] = (uint8_t)(REG32(base + 0x10u) & 0xFFu);
    return true;
}

bool hw_i2c_write(uint8_t bus, uint8_t addr7, const uint8_t *data, uint8_t len)
{
    if (data == NULL || len == 0u) {
        return false;
    }
    const uint32_t base = i2c_base(bus);
    bool ok = i2c_start(base, addr7, false, false);
    if (ok) {
        ok = i2c_write_bytes(base, data, len);
    }
    i2c_stop(base);
    const bool idle_ok = i2c_wait_idle(base);
    return ok && idle_ok;
}

bool hw_i2c_read(uint8_t bus, uint8_t addr7, uint8_t *data, uint8_t len)
{
    if (data == NULL || len == 0u) {
        return false;
    }
    const uint32_t base = i2c_base(bus);
    bool ok = i2c_start(base, addr7, true, len == 1u);
    if (ok) {
        ok = i2c_read_bytes(base, data, len);
    }
    if (!ok) {
        i2c_stop(base);
    }
    const bool idle_ok = i2c_wait_idle(base);
    return ok && idle_ok;
}

bool hw_i2c_write_read(uint8_t bus, uint8_t addr7, const uint8_t *tx, uint8_t tx_len,
                       uint8_t *rx, uint8_t rx_len)
{
    if (tx == NULL || tx_len == 0u || rx == NULL || rx_len == 0u) {
        return false;
    }
    const uint32_t base = i2c_base(bus);
    bool ok = i2c_start(base, addr7, false, false);
    if (ok) {
        ok = i2c_write_bytes(base, tx, tx_len);
    }
    if (ok) {
        ok = i2c_start(base, addr7, true, rx_len == 1u); /* repeated START */
    }
    if (ok) {
        ok = i2c_read_bytes(base, rx, rx_len);
    }
    if (!ok) {
        i2c_stop(base);
    }
    const bool idle_ok = i2c_wait_idle(base);
    return ok && idle_ok;
}

/* ---- ADC1 ----------------------------------------------------------------- */
void hw_adc_init(void)
{
    ADC1_CR1 = 0u;
    ADC1_CR2 = 0u;
    ADC1_SMPR2 = (7u << 0) | (7u << 3); /* channels 0,1: 239.5 cycles */
    ADC1_SQR1 = 0u;                     /* 1 regular conversion */
    ADC1_CR2 |= (1u << 0);              /* ADON */
    for (volatile uint32_t t = 0; t < 10000u; ++t) {
    }
    ADC1_CR2 |= (1u << 3);              /* RSTCAL */
    while (ADC1_CR2 & (1u << 3)) {
    }
    ADC1_CR2 |= (1u << 2);              /* CAL */
    while (ADC1_CR2 & (1u << 2)) {
    }
    ADC1_CR2 |= (7u << 17) | (1u << 20); /* EXTSEL=SWSTART, EXTTRIG */
}

bool hw_adc_read(uint8_t channel, uint16_t *raw)
{
    if (raw == NULL || channel > 17u) {
        return false;
    }
    ADC1_SQR3 = (uint32_t)(channel & 0x1Fu);
    ADC1_CR2 |= (1u << 22); /* SWSTART */
    for (uint32_t t = 0; t < 100000u; ++t) {
        if (ADC1_SR & (1u << 1)) { /* EOC */
            *raw = (uint16_t)(ADC1_DR & 0x0FFFu);
            return true;
        }
    }
    return false;
}

/* ---- TIM3 PWM (suspension) ------------------------------------------------ */
static uint32_t s_pwm_arr = BOARD_SUSP_PWM_ARR;
static uint32_t s_pwm_neutral = BOARD_SUSP_PWM_NEUTRAL;
static uint32_t s_pwm_span = BOARD_SUSP_PWM_SPAN;

void hw_pwm_init(void)
{
    /* AFIO_MAPR TIM3_REMAP[1:0] = 11: full remap PC6..PC9 */
    AFIO_MAPR = (AFIO_MAPR & ~(3u << 10)) | (3u << 10);

    uint32_t psc = 0u;
    if (s_tim3_clk_hz >= 24000000u) {
        /* Nominal 72 MHz: /3 prescaler, 1200 counts -> 20 kHz, 50% = 600. */
        s_pwm_arr = BOARD_SUSP_PWM_ARR;
        s_pwm_neutral = BOARD_SUSP_PWM_NEUTRAL;
        s_pwm_span = BOARD_SUSP_PWM_SPAN;
        psc = s_tim3_clk_hz / ((s_pwm_arr + 1u) * BOARD_SUSP_PWM_HZ);
        if (psc > 0u) {
            psc -= 1u;
        }
    } else if (s_tim3_clk_hz == 8000000u) {
        /* HSE/PLL fallback: 8 MHz / 400 counts = 20 kHz, 50% = 200. */
        s_pwm_arr = 399u;
        s_pwm_neutral = 200u;
        s_pwm_span = 160u;
        psc = 0u;
    } else {
        /* Generic integer clock: choose the largest period <= 1200 that gives
         * an exact-enough 20 kHz rate without changing the PWM semantics. */
        uint32_t divisor = s_tim3_clk_hz / BOARD_SUSP_PWM_HZ;
        if (divisor < 4u) {
            divisor = 4u;
        }
        s_pwm_arr = divisor - 1u;
        s_pwm_neutral = (divisor / 2u);
        s_pwm_span = (divisor * 40u) / 100u;
        psc = 0u;
    }
    TIM3_PSC = psc;
    TIM3_ARR = s_pwm_arr;
    /* PWM mode 1 (OCxM=110) + output compare preload (OCxPE=1) on all 4 channels */
    TIM3_CCMR1 = (6u << 4) | (1u << 3) | (6u << 12) | (1u << 11);
    TIM3_CCMR2 = (6u << 4) | (1u << 3) | (6u << 12) | (1u << 11);
    TIM3_CCR1 = s_pwm_neutral;
    TIM3_CCR2 = s_pwm_neutral;
    TIM3_CCR3 = s_pwm_neutral;
    TIM3_CCR4 = s_pwm_neutral;
    TIM3_CCER = (1u << 0) | (1u << 4) | (1u << 8) | (1u << 12); /* CC1E..CC4E */
    TIM3_EGR = 1u;                    /* UG: load shadow registers */
    TIM3_SR = 0u;
    TIM3_CR1 = (1u << 7) | (1u << 0); /* ARPE | CEN */
}

void hw_pwm_set_suspension(const int32_t pwm_pm[4])
{
    if (pwm_pm == NULL) {
        return;
    }
    volatile uint32_t *ccr[4] = {&TIM3_CCR1, &TIM3_CCR2, &TIM3_CCR3, &TIM3_CCR4};
    for (unsigned i = 0; i < 4u; ++i) {
        int32_t pm = pwm_pm[i];
        if (pm > 1000) {
            pm = 1000;
        } else if (pm < -1000) {
            pm = -1000;
        }
        int32_t compare = (int32_t)s_pwm_neutral + (pm * (int32_t)s_pwm_span) / 1000;
        if (compare < 0) {
            compare = 0;
        } else if (compare > (int32_t)s_pwm_arr) {
            compare = (int32_t)s_pwm_arr;
        }
        *ccr[i] = (uint32_t)compare;
    }
}

/* ---- SPI1 + LCD control pins (bus only, no panel protocol) --------------- */
void hw_lcd_init_pins(void)
{
    /* MSTR | BR=/8 (010) | SPE | SSM | SSI */
    SPI1_CR1 = (1u << 2) | (2u << 3) | (1u << 6) | (1u << 8) | (1u << 9);
}

/* ---- keys / LED ----------------------------------------------------------- */
void hw_gpio_misc_init(void)
{
    /* Pin directions are configured in gpio_init_all(); nothing else to do. */
}

bool hw_key_pressed(uint8_t key)
{
    if (key == 1u) {
        return (REG32(GPIOB_BASE + GPIO_IDR) & (1u << BOARD_PIN_KEY1)) == 0u;
    }
    if (key == 2u) {
        return (REG32(GPIOB_BASE + GPIO_IDR) & (1u << BOARD_PIN_KEY2)) == 0u;
    }
    return false;
}

void hw_led_set(bool on)
{
    if (on) {
        gpio_reset(GPIOC_BASE, BOARD_PIN_LED_STAT);
    } else {
        gpio_set(GPIOC_BASE, BOARD_PIN_LED_STAT);
    }
}

/* ---- CAN1 ----------------------------------------------------------------- */
void hw_can1_init(void)
{
    /* AFIO_MAPR CAN_REMAP[1:0] = 10: CAN_RX=PB8, CAN_TX=PB9 */
    AFIO_MAPR = (AFIO_MAPR & ~(3u << 14)) | (2u << 14);

    CAN_MCR &= ~(1u << 1); /* exit sleep */
    CAN_MCR |= (1u << 0);  /* enter initialization */
    for (uint32_t t = 0; t < 100000u && !(CAN_MSR & (1u << 0)); ++t) {
    }
    /* 500 kbit/s @ 36 MHz APB1: BRP=4, TS1=14 tq, TS2=3 tq, SJW=1 tq */
    CAN_BTR = 0x002D0003u;
    /* Filter bank 0: 32-bit mask mode, accept all, FIFO0 */
    CAN_FMR = 1u;    /* filter init mode */
    CAN_FA1R = 0u;   /* deactivate filter 0 */
    CAN_FM1R = 0u;   /* mask mode */
    CAN_FS1R = 0u;   /* 32-bit scale */
    CAN_FFA1R = 0u;  /* FIFO0 */
    CAN_FR1_0 = 0u;
    CAN_FR2_0 = 0u;  /* mask 0 = don't care */
    CAN_FA1R = 1u;   /* activate filter 0 */
    CAN_FMR = 0u;    /* leave filter init */
    /* Normal mode, ABOM (auto bus-off management) */
    CAN_MCR = (1u << 6);
    for (uint32_t t = 0; t < 100000u && (CAN_MSR & (1u << 0)); ++t) {
    }
}

/* bxCAN transmit: three hardware mailboxes plus a small software FIFO so a
 * burst of four wheel commands is not truncated to one frame per control tick.
 * Only main-loop context calls these functions. */
#define CAN_TXQ_LEN 16u
#define CAN_TSR_TME_MASK (7u << 26)
typedef struct {
    uint16_t std_id;
    uint8_t dlc;
    uint8_t data[8];
} can_tx_item_t;

static can_tx_item_t s_can_txq[CAN_TXQ_LEN];
static uint8_t s_can_txq_head = 0u;
static uint8_t s_can_txq_tail = 0u;
static uint8_t s_can_txq_count = 0u;
static uint32_t s_can_txq_overruns = 0u;

static void can_mailbox_write(uint32_t mb, const can_tx_item_t *f)
{
    const uint32_t base = CAN1_BASE + 0x180u + mb * 0x10u;
    REG32(base + 0x00u) = ((uint32_t)(f->std_id & 0x7FFu) << 21);
    REG32(base + 0x04u) = (uint32_t)(f->dlc & 0x0Fu);
    uint32_t lo = 0u, hi = 0u;
    for (uint8_t i = 0u; i < 8u; ++i) {
        const uint32_t b = (i < f->dlc) ? (uint32_t)f->data[i] : 0u;
        if (i < 4u) {
            lo |= b << (8u * i);
        } else {
            hi |= b << (8u * (i - 4u));
        }
    }
    REG32(base + 0x08u) = lo;
    REG32(base + 0x0Cu) = hi;
    REG32(base + 0x00u) |= 1u; /* TXRQ */
}

void hw_can1_tx_service(void)
{
    while (s_can_txq_count != 0u) {
        const uint32_t tsr = CAN_TSR;
        int32_t mb = -1;
        for (uint32_t i = 0u; i < 3u; ++i) {
            if (tsr & (1u << (26u + i))) {
                mb = (int32_t)i;
                break;
            }
        }
        if (mb < 0) {
            return;
        }
        const can_tx_item_t f = s_can_txq[s_can_txq_tail];
        s_can_txq_tail = (uint8_t)((s_can_txq_tail + 1u) % CAN_TXQ_LEN);
        s_can_txq_count--;
        can_mailbox_write((uint32_t)mb, &f);
    }
}

bool hw_can1_cancel_tx(void)
{
    s_can_txq_head = 0u;
    s_can_txq_tail = 0u;
    s_can_txq_count = 0u;
    uint32_t abrq = 0u;
    const uint32_t tsr = CAN_TSR;
    for (uint32_t i = 0u; i < 3u; ++i) {
        if (!(tsr & (1u << (26u + i)))) {
            abrq |= 1u << (7u + 8u * i);
        }
    }
    if (abrq != 0u) {
        CAN_TSR = abrq;
    }
    for (uint32_t t = 0; t < 100000u; ++t) {
        if ((CAN_TSR & CAN_TSR_TME_MASK) == CAN_TSR_TME_MASK) {
            return true;
        }
    }
    return false;
}

bool hw_can1_send(uint16_t std_id, const uint8_t *data, uint8_t dlc)
{
    if (dlc > 8u || (data == NULL && dlc != 0u)) {
        return false;
    }
    if (s_can_txq_count >= CAN_TXQ_LEN) {
        /* Fresh samples matter more than stale queued motion commands. */
        s_can_txq_tail = (uint8_t)((s_can_txq_tail + 1u) % CAN_TXQ_LEN);
        s_can_txq_count--;
        s_can_txq_overruns++;
    }
    can_tx_item_t *slot = &s_can_txq[s_can_txq_head];
    slot->std_id = std_id;
    slot->dlc = dlc;
    for (uint8_t i = 0u; i < 8u; ++i) {
        slot->data[i] = (i < dlc) ? data[i] : 0u;
    }
    s_can_txq_head = (uint8_t)((s_can_txq_head + 1u) % CAN_TXQ_LEN);
    s_can_txq_count++;
    hw_can1_tx_service();
    return true;
}

/* ---- IWDG ----------------------------------------------------------------- */
void hw_watchdog_init(void)
{
    IWDG_KR = 0x5555u; /* unlock PR/RLR */
    for (uint32_t t = 0; t < 100000u && (IWDG_SR & 3u) != 0u; ++t) {
    }
    IWDG_PR = 3u;      /* /32: LSI ~40 kHz / 32 = 1250 Hz */
    for (uint32_t t = 0; t < 100000u && (IWDG_SR & 1u) != 0u; ++t) {
    }
    IWDG_RLR = 1249u;  /* ~1.0 s nominal timeout (LSI tolerant) */
    for (uint32_t t = 0; t < 100000u && (IWDG_SR & 2u) != 0u; ++t) {
    }
    IWDG_KR = 0xAAAAu; /* reload */
    IWDG_KR = 0xCCCCu; /* start */
}

void hw_watchdog_feed(void)
{
    IWDG_KR = 0xAAAAu;
}

/* ---- board_init ----------------------------------------------------------- */
void board_init(void)
{
    clock_init();
    gpio_init_all();
    hw_systick_init();
    (void)hw_uart1_init();
    hw_uart2_init();
    i2c_init_bus(I2C1_BASE);
    i2c_init_bus(I2C2_BASE);
    hw_adc_init();
    hw_pwm_init();
    hw_lcd_init_pins();
    hw_gpio_misc_init();
    hw_led_set(false);
    hw_watchdog_init();
}
